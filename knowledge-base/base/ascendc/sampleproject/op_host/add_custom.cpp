#include <cstring>
#include "register/op_def_registry.h"
#include "tiling/platform/platform_ascendc.h"
#include "../op_kernel/add_custom_tiling.h"

namespace optiling {

// 双缓冲 + 三类 buffer(x1/x2/y): UB 同时需要 BUFFER_NUM * 3 份 tile
static constexpr int64_t TILE_BUF_COPIES = 2 /*BUFFER_NUM*/ * 3;

static ge::graphStatus TilingFunc(gert::TilingContext* context) {
    if (context == nullptr) {
        return ge::GRAPH_FAILED;
    }

    // ---- 1. 形状与数据类型 ----
    auto x1Shape = context->GetInputShape(0);
    auto x1Desc  = context->GetInputDesc(0);
    if (x1Shape == nullptr || x1Desc == nullptr) {
        return ge::GRAPH_FAILED;
    }
    auto dims = x1Shape->GetStorageShape();
    int64_t totalLength = 1;
    for (size_t i = 0; i < dims.GetDimNum(); ++i) {
        totalLength *= (int64_t)dims.GetDim(i);   // 左操作数已是 int64_t, 逐维相乘不溢出 (RED-9)
    }
    if (totalLength <= 0) {
        return ge::GRAPH_FAILED;
    }

    ge::DataType dt = x1Desc->GetDataType();
    uint32_t dtypeKey = 0;
    int64_t  dtypeSize = 4;
    if (dt == ge::DT_FLOAT16) { dtypeKey = 1; dtypeSize = 2; }
    else if (dt == ge::DT_BF16) { dtypeKey = 2; dtypeSize = 2; }
    else { dtypeKey = 0; dtypeSize = 4; }           // DT_FLOAT 及其它按 fp32 处理
    int64_t alignNum = 32 / dtypeSize;              // fp32=8, fp16/bf16=16

    // ---- 2. 平台参数 (HOST-3: 判空 + 有符号 <=0 + 无符号 ==0) ----
    auto platformInfoPtr = context->GetPlatformInfo();
    if (platformInfoPtr == nullptr) {
        return ge::GRAPH_FAILED;                     // 严禁对空指针解引用
    }
    auto ascendcPlatform = platform_ascendc::PlatformAscendC(platformInfoPtr);

    int64_t coreNum = (int64_t)ascendcPlatform.GetCoreNumAiv();  // 矢量算子用 AIV 核数, 不是 GetCoreNum
    if (coreNum <= 0) {
        return ge::GRAPH_FAILED;                     // 有符号数: <=0 拦截
    }

    uint64_t ubSize = 0;
    ascendcPlatform.GetCoreMemSize(platform_ascendc::CoreMemType::UB, ubSize);
    if (ubSize == 0) {
        return ge::GRAPH_FAILED;                     // 无符号数: 只能 ==0 拦截, 严禁写 <=0
    }

    // ---- 3. UB 预算推导单 tile 元素数 (按 32B 对齐下取整, 吃满 UB) ----
    int64_t tileLength = (int64_t)(ubSize / (uint64_t)(TILE_BUF_COPIES * dtypeSize));
    tileLength = (tileLength / alignNum) * alignNum; // 下取整到 32B 粒度
    if (tileLength < alignNum) {
        tileLength = alignNum;
    }
    if (tileLength > totalLength) {
        // 单核即可容纳, tile 取能覆盖全量的 32B 对齐值
        tileLength = ((totalLength + alignNum - 1) / alignNum) * alignNum;
    }

    // ---- 4. 多核切分: 每核区间按 32B 对齐, 杜绝核间 cacheline 踩踏 (铁律 3) ----
    int64_t totalUnits   = (totalLength + alignNum - 1) / alignNum;
    int64_t unitsPerCore = (totalUnits + coreNum - 1) / coreNum;
    int64_t blockLength  = unitsPerCore * alignNum;
    int64_t usedCoreNum  = (totalLength + blockLength - 1) / blockLength;
    if (usedCoreNum < 1) {
        usedCoreNum = 1;
    }
    if (usedCoreNum > coreNum) {
        usedCoreNum = coreNum;
    }

    // ---- 5. 写回 TilingData ----
    AddCustomTilingData tilingData;
    tilingData.totalLength = totalLength;
    tilingData.blockLength = blockLength;
    tilingData.tileLength  = tileLength;
    tilingData.alignNum    = alignNum;
    tilingData.usedCoreNum = (uint32_t)usedCoreNum;
    tilingData.dtypeKey    = dtypeKey;

    context->SetBlockDim((uint32_t)usedCoreNum);

    // CANN 9.1.0 gert::TilingData 无 InitData/CopyData: 判容量后 memcpy 到 GetData(), 再 SetDataSize
    auto rawTilingData = context->GetRawTilingData();
    if (rawTilingData == nullptr ||
        rawTilingData->GetCapacity() < sizeof(AddCustomTilingData)) {
        return ge::GRAPH_FAILED;
    }
    std::memcpy(rawTilingData->GetData(), &tilingData, sizeof(AddCustomTilingData));
    rawTilingData->SetDataSize(sizeof(AddCustomTilingData));

    return ge::GRAPH_SUCCESS;
}

} // namespace optiling

namespace ops {

class AddCustom : public OpDef {
public:
    explicit AddCustom(const char* name) : OpDef(name) {
        this->Input("x1")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT, ge::DT_FLOAT16, ge::DT_BF16})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});

        this->Input("x2")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT, ge::DT_FLOAT16, ge::DT_BF16})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});

        this->Output("y")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT, ge::DT_FLOAT16, ge::DT_BF16})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});

        this->AICore()
            .SetTiling(optiling::TilingFunc);

        // A2/A3 代际 (membase 矢量). A5/950(arch35, RegBase) 编程模型不同, 需另行适配后再 AddConfig。
        this->AICore().AddConfig("ascend910b");
        this->AICore().AddConfig("ascend910_93");
    }
};

OP_ADD(AddCustom);

} // namespace ops
