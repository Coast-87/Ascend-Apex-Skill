# 跨算子实战经验对照（01 / 02 / 07 / 08 / 09 号赛题）

> 汇总 5 道不同范式赛题在 CANN 9.1.0 / Ascend 910B 上沉淀的高价值经验，展示**如何按算子族适配策略、以及何时判定 D 类物理地板及时止损**。

| 赛题 | 算子族 | 关键突破动作 | 踩出的核心平台/硬件坑 | 最终结论与启发 |
|---|---|---|---|---|
| **01-ConcatD** | `memory-layout` | 连续轴合并 + 2D DMA + 大张量实测有效带宽 `976 GB/s` | 1) `EVENT_ID2/3` 在 AIV `MTE3_MTE2` 静默失效（`HW-005`）<br/>2) `libnnopbase` 跨调用崩溃（逐例独立进程规避）<br/>3) 去掉 `thread_local` 缓存（`OVR-005`） | 典型 **D 类物理地板止损范本**：空核 `2.5–5.6 µs`，大 shape 满带宽，果断结题不空耗 |
| **02-ConfusionTransposeD** | `memory-layout` | `64×64` Tile + `+32B` UB 间隔 + 6 次倍增索引表；`1024²` 从 `3249 -> 11–13.9 µs`；用 `aclopCompileAndExecute` 跑真机原 TBE 对拍 | 1) `fastdiv` 同时膨胀 `64B` 元数据导致达标数 `10/34 -> 6/34`，果断回滚（`NEG-009`）<br/>2) `uint32` 字节 stride 8 GiB 截断<br/>3) 不把二进制变小等同于提速 | 严守“单因果实验 + 退化即回滚 + 469 例预毒化逐字节对拍”工程纪律 |
| **07-PReluGradUpdate** | `elementwise-quant` | 去掉 5 处 `.AutoContiguous()`（`-20%`）+ 扩满 UB + 大 shape 1D 搬运（`3.5×`）+ 小 `inner` 周期权重向量（`27×`） | 1) `Compares` `count*sizeof(T)` 需 256B 对齐否则 Release 出垃圾（`HW-009`）<br/>2) `bf16` 标量转换后端崩溃（`HW-010`）<br/>3) `thread_local` 缓存平台 5/5 RE（`OVR-005`）<br/>4) `best_time` 动态刷新（`JF-003`） | 端到端分段计时 `[gws/launch/sync]` 精准定位固定开销与框架地板 |
| **08-QuantUpdateScatter** | `elementwise-quant` | 外层列 tile / 内层 scatter 行复用 scale/zp（搬运 `2R -> 2`）+ 跳过无 scatter 核 + 小列对齐收缩 | 1) 残留强制 `tilingKey` 调试代码导致测试点 1 45.31% WA<br/>2) `zero_point` 须在 `CAST_RINT` 之前加进 fp32 | 提测前强制审计调试宏；对照开源/内置源码逐项校验舍入语义 |
| **09-StridedSliceGrad** | `memory-layout` | 切片计划下沉 Kernel UB `BuildPlan()` + `DataTypeForBinQuery` 把 224 列收敛为 1 份二进制 + 按字宽模板分发 | Host 侧 `InputsDataDependency`/`GetInputTensor` 在平台取到空/脏指针引发 `561002` / `SIGSEGV`（`OVR-006`） | 数据依赖输入一律下沉设备侧；多 dtype 笛卡尔积必须收敛二进制防编译超时 |
