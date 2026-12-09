# {{OP_NAME}} 自适应扩展模块：广播周期、低精度量化与框架地板（`elementwise-quant`）

## 1. 广播 / 散射访存复用策略
- 大 `inner` 连续搬运 vs 小 `inner` 周期权重物化交界点：*(待填写)*
- Scale / ZeroPoint 复用维度（列 tile 外层 vs 行内层）：*(待填写)*

## 2. 精度、舍入与对齐防雷检查
- `Compares` `count * sizeof(T)` 256B 对齐（`CMP_UNIT_ELEMS = 128`）：*(已确认 / 待确认)*
- `bf16` 标量零与标量转换绕过（无直接 cast）：*(已确认 / 待确认)*
- 量化舍入顺序（先加 `zero_point` 再 `CAST_RINT`）与 `±0` 逻辑对比：*(待确认)*

## 3. 端到端分段计时与框架地板（`[gws / launch / sync]`）
- 是否已去掉冗余 `.AutoContiguous()`：*(待确认)*
- 小 shape 单次调用分段耗时 vs 内置 `aclnn` 标杆：*(待测)*
