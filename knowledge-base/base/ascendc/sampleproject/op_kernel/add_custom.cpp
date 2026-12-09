#include "kernel_operator.h"
#include "add_custom_tiling.h"
#ifndef __CCE_KT_TEST__
#include "tiling_key_add_custom.h"
#endif

using namespace AscendC;

// 核内禁止调用 host libm / STL (铁律 4): 需要的标量工具一律手写内联模板
template<typename P>
__aicore__ inline P dev_min(P a, P b) {
    return a < b ? a : b;
}

// 双缓冲深度: 2 即 ping-pong, 让 CopyIn / Compute / CopyOut 三级流水重叠 (铁律 1)
constexpr int32_t BUFFER_NUM = 2;

/**
 * @brief 逐元素加法核函数骨架 (y = x1 + x2)
 *
 * 本模板沉淀了昇腾 Ascend C 高性能矢量算子的标准数据流范式:
 *   - 搬运用 TQue(深度=2) 做 Double Buffer, 让三级流水重叠 (铁律 1)
 *   - 核内 fp32 临时计算量用 TBuf (VECCALC), 每 Get 复用同一块, 不占队列槽位 (铁律 1)
 *   - GM <-> UB 一律 DataCopyPad(Ext 参数), 尾块自动补零/截断, 杜绝 32B 越界 (铁律 3)
 *   - 全程 int64_t 偏移, 杜绝大张量 32 位溢出 (RED-9)
 *   - 低精度(fp16/bf16)统一 Cast 到 fp32 计算再 Cast 回:
 *       昇腾矢量二元 API 的 SupportType 只含 {half,float,int16,int32}, **不含 bfloat16_t**,
 *       bf16 直接 Add 会编译失败 (vadd 报 "need __ubuf__ half*"); 且 fp16 直接累加精度差.
 *       fp32 则直接 Add, 不分配 scratch, 不浪费 UB.
 */
template<typename T>
class KernelAdd {
public:
    __aicore__ inline KernelAdd() {}

    __aicore__ inline void Init(GM_ADDR x1, GM_ADDR x2, GM_ADDR y, const AddCustomTilingData& tiling) {
        tileLength_ = tiling.tileLength;

        // 每核负责一段互不重叠、起址天然 32B 对齐的区间 (铁律 3: 防多核 cacheline 踩踏)
        int64_t blockIdx    = (int64_t)GetBlockIdx();
        int64_t coreOffset  = blockIdx * tiling.blockLength;
        myLength_ = 0;
        if (coreOffset < tiling.totalLength) {
            myLength_ = dev_min<int64_t>(tiling.blockLength, tiling.totalLength - coreOffset);
        }

        x1Gm_.SetGlobalBuffer((__gm__ T*)x1 + coreOffset, myLength_);
        x2Gm_.SetGlobalBuffer((__gm__ T*)x2 + coreOffset, myLength_);
        yGm_.SetGlobalBuffer((__gm__ T*)y  + coreOffset, myLength_);

        // tileLength_ 已在 Host 侧按 32B 对齐, 单 tile 字节数天然是 32 的整数倍
        pipe_.InitBuffer(inQueueX1_, BUFFER_NUM, tileLength_ * sizeof(T));
        pipe_.InitBuffer(inQueueX2_, BUFFER_NUM, tileLength_ * sizeof(T));
        pipe_.InitBuffer(outQueueY_, BUFFER_NUM, tileLength_ * sizeof(T));
        // 仅低精度才需要 fp32 scratch; fp32 直接算, 省掉三块 UB
        if constexpr (!IsSameType<T, float>::value) {
            pipe_.InitBuffer(calcBufX1_, tileLength_ * sizeof(float));
            pipe_.InitBuffer(calcBufX2_, tileLength_ * sizeof(float));
            pipe_.InitBuffer(calcBufY_,  tileLength_ * sizeof(float));
        }
    }

    __aicore__ inline void Process() {
        for (int64_t offset = 0; offset < myLength_; offset += tileLength_) {
            int64_t curLen = dev_min<int64_t>(tileLength_, myLength_ - offset);
            CopyIn(offset, curLen);
            Compute(curLen);
            CopyOut(offset, curLen);
        }
    }

private:
    __aicore__ inline void CopyIn(int64_t offset, int64_t curLen) {
        LocalTensor<T> x1Local = inQueueX1_.AllocTensor<T>();
        LocalTensor<T> x2Local = inQueueX2_.AllocTensor<T>();

        DataCopyExtParams copyParams;
        copyParams.blockCount = 1;
        copyParams.blockLen   = (uint32_t)(curLen * sizeof(T)); // 实际有效字节数, 非对齐由 Pad 兜底
        copyParams.srcStride  = 0;
        copyParams.dstStride  = 0;
        copyParams.rsv        = 0;

        DataCopyPadExtParams<T> padParams;
        padParams.isPad        = true;
        padParams.leftPadding  = 0;
        padParams.rightPadding = 0;                   // 尾块自动补零到 32B 边界
        padParams.paddingValue = static_cast<T>(0);

        DataCopyPad(x1Local, x1Gm_[offset], copyParams, padParams);
        DataCopyPad(x2Local, x2Gm_[offset], copyParams, padParams);

        inQueueX1_.EnQue(x1Local);
        inQueueX2_.EnQue(x2Local);
    }

    __aicore__ inline void Compute(int64_t curLen) {
        LocalTensor<T> x1Local = inQueueX1_.DeQue<T>();
        LocalTensor<T> x2Local = inQueueX2_.DeQue<T>();
        LocalTensor<T> yLocal  = outQueueY_.AllocTensor<T>();
        int32_t count = (int32_t)curLen;

        // 矢量指令逐元素相加 (真正吃满 AI Core 矢量流水, 替代标量 SetValue/GetValue 循环)
        if constexpr (IsSameType<T, float>::value) {
            Add(yLocal, x1Local, x2Local, count);
        } else {
            // 低精度先 Cast 到 fp32 (CAST_NONE: 16bit->fp32 无损), 算完再 CAST_RINT 舍回
            LocalTensor<float> x1Fp32 = calcBufX1_.Get<float>();
            LocalTensor<float> x2Fp32 = calcBufX2_.Get<float>();
            LocalTensor<float> yFp32  = calcBufY_.Get<float>();
            Cast(x1Fp32, x1Local, RoundMode::CAST_NONE, count);
            Cast(x2Fp32, x2Local, RoundMode::CAST_NONE, count);
            Add(yFp32, x1Fp32, x2Fp32, count);
            Cast(yLocal, yFp32, RoundMode::CAST_RINT, count);
        }

        outQueueY_.EnQue(yLocal);
        inQueueX1_.FreeTensor(x1Local);   // KERNEL-2: 所有路径 Alloc/Free 配对, 杜绝槽位泄漏死锁
        inQueueX2_.FreeTensor(x2Local);
    }

    __aicore__ inline void CopyOut(int64_t offset, int64_t curLen) {
        LocalTensor<T> yLocal = outQueueY_.DeQue<T>();

        DataCopyExtParams copyParams;
        copyParams.blockCount = 1;
        copyParams.blockLen   = (uint32_t)(curLen * sizeof(T)); // 只回写有效字节, 自动丢弃 UB 尾部 dummy
        copyParams.srcStride  = 0;
        copyParams.dstStride  = 0;
        copyParams.rsv        = 0;

        DataCopyPad(yGm_[offset], yLocal, copyParams);
        outQueueY_.FreeTensor(yLocal);
    }

    TPipe pipe_;
    TQue<TPosition::VECIN, BUFFER_NUM> inQueueX1_;
    TQue<TPosition::VECIN, BUFFER_NUM> inQueueX2_;
    TQue<TPosition::VECOUT, BUFFER_NUM> outQueueY_;
    // 核内 fp32 计算暂存 (仅低精度实例化时使用)
    TBuf<TPosition::VECCALC> calcBufX1_;
    TBuf<TPosition::VECCALC> calcBufX2_;
    TBuf<TPosition::VECCALC> calcBufY_;

    GlobalTensor<T> x1Gm_;
    GlobalTensor<T> x2Gm_;
    GlobalTensor<T> yGm_;

    int64_t tileLength_;
    int64_t myLength_;
};

// 入口按精度键分派模板实例 (KERNEL-7: 用运行期分派 + 模板, 严禁 TILING_KEY_IS 宏)
extern "C" __global__ __aicore__ void add_custom(
    GM_ADDR x1,
    GM_ADDR x2,
    GM_ADDR y,
    GM_ADDR workspace,
    GM_ADDR tiling) {
    // 标记为纯矢量(AIV)核: 否则编译器无法自动推导核类型, 矢量指令(vadd 等)会报
    // "the 1st parameter maybe need a type '__ubuf__ half *'" (KERNEL-入口铁律)
    KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIV_ONLY);
    GET_TILING_DATA(tilingData, tiling);

    if (tilingData.dtypeKey == 1) {
        KernelAdd<half> op;
        op.Init(x1, x2, y, tilingData);
        op.Process();
    } else if (tilingData.dtypeKey == 2) {
        KernelAdd<bfloat16_t> op;
        op.Init(x1, x2, y, tilingData);
        op.Process();
    } else {
        KernelAdd<float> op;
        op.Init(x1, x2, y, tilingData);
        op.Process();
    }
}
