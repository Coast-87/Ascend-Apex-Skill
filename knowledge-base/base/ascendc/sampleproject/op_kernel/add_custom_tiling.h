#ifndef ADD_CUSTOM_TILING_H
#define ADD_CUSTOM_TILING_H

#include <cstdint>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Host 与 Kernel 之间唯一的数据契约 (纯 POD 结构体)
 *
 * 红线 RED-9：所有涉及 GM 偏移量、总元素数、stride 的字段一律 int64_t，
 * 防止大张量 (N*C*H*W > 2^31) 在 32 位下静默溢出。
 * 结构体内严禁成员函数 / 虚函数 / 指针 / 引用 / STL，仅标量与定长数组。
 */
struct AddCustomTilingData {
    int64_t  totalLength;   // 张量总元素数 (int64 防溢出)
    int64_t  blockLength;   // 每个 AI Core 负责的元素数 (已按 32B 对齐取整)
    int64_t  tileLength;    // 单次搬运/计算 tile 的元素数 (32B 对齐, 由 UB 预算推导)
    int64_t  alignNum;      // 当前 dtype 的 32B 对齐元素粒度 (fp32=8, fp16/bf16=16)
    uint32_t usedCoreNum;   // 实际启用的核数 (= SetBlockDim 值)
    uint32_t dtypeKey;      // 精度/调度键: 0=fp32, 1=fp16, 2=bf16 (KERNEL-6: 仅编码精度, 不绑运算类型)
};

#ifdef __cplusplus
}
#endif

// --- Host(CPU g++) / Device(毕昇) 跨空间编译保护宏 (铁律 2) ---
#ifndef __aicore__
#define __aicore__
#endif

#ifndef __gm__
#define __gm__
#endif

// --- CopyTilingData 展开宏: 逐字段标量加载, 规避 __gm__ 指针跨空间拷贝构造 (铁律 2) ---
#ifndef GET_TILING_DATA
__aicore__ inline void CopyTilingData(AddCustomTilingData& dst, __gm__ const AddCustomTilingData* src) {
    dst.totalLength = src->totalLength;
    dst.blockLength = src->blockLength;
    dst.tileLength  = src->tileLength;
    dst.alignNum    = src->alignNum;
    dst.usedCoreNum = src->usedCoreNum;
    dst.dtypeKey    = src->dtypeKey;
}

#define GET_TILING_DATA(tdata, ptr) \
    AddCustomTilingData tdata; \
    CopyTilingData(tdata, (__gm__ const AddCustomTilingData*)(ptr))
#endif

#ifndef GET_TILING_DATA_WITH_STRUCT
#define GET_TILING_DATA_WITH_STRUCT(T, tdata, ptr) GET_TILING_DATA(tdata, ptr)
#endif

#endif // ADD_CUSTOM_TILING_H
