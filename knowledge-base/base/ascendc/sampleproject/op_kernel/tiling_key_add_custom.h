#ifndef TILING_KEY_ADD_CUSTOM_H
#define TILING_KEY_ADD_CUSTOM_H

#include <cstdint>

/**
 * @brief 精度分发键 (与 AddCustomTilingData::dtypeKey 取值一一对应)
 *
 * KERNEL-6：TilingKey 只编码精度 / 调度模式整型，运算数据类型由 op_host 的
 * DataType 列表驱动；核函数内按 dtypeKey 选择模板实例，严禁使用 TILING_KEY_IS 宏。
 */
enum class AddCustomDtypeKey : uint32_t {
    FP32 = 0,
    FP16 = 1,
    BF16 = 2
};

#endif // TILING_KEY_ADD_CUSTOM_H
