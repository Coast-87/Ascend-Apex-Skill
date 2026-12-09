# Layer 1 相对 Layer 0 的实测覆写铁律（CANN 9.1.0 / Ascend 910B `dav_c220`）

> **仲裁原则**：Layer 0（`knowledge-base/base/`）提供通用 0→1 Ascend C 规范与跨代参考；进入 **CANN 9.1.0 / Ascend 910B（`dav_c220`）性能冲榜** 后，凡与下表冲突的条款，**一律以本文件实测结论为准**。新发现的覆写规则通过 `scripts/kb/kb_manager.py add-entry --target overrides` 持续追加。

---

### [OVR-001] 核类型选择：含 `SyncAll`/FFTS+ 必用 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)`，纯 AIV 无同步核默认 `AIV_ONLY` 经 A/B 裁决 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R3/R4, 06-PadV3Grad R11)
- **被覆写的 Layer 0 默认建议**：一刀切全用 `KERNEL_TYPE_AIV_ONLY` 或盲目全用 `KERNEL_TYPE_MIX_AIV_1_0`。
- **910B CANN 9.1.0 实测结论**：
  1. 含跨核同步（`SyncAll` / FFTS+）的调度使用 `KERNEL_TYPE_AIV_ONLY` 会因缺少 FFTS+ 上下文直接报 **`ACL error 507035`**；在 `03-CTCLossV2` 上 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)` 领先 `0.12–1.20 µs`。
  2. **边界反转（`06-PadV3Grad` R11 48 例独占 NPU A/B）**：纯矢量无跨核同步算子开启 `MIX_AIV_1_0` 实测反退 **`0.964× warm / 0.979× first3`**（30–40 核普亏 `5%–14%`）。
- **生效动作**：含 `SyncAll`/FFTS+ 或 Cube-Vector 协同的算子强制 `KERNEL_TYPE_MIX_AIV_1_0` + `SetSyncBaseAddr(0)`；纯 AIV 无跨核同步算子默认保留 `KERNEL_TYPE_AIV_ONLY`，仅当单变量背靠背 A/B 证实 `MIX` 净胜时才切换。

### [OVR-002] 低延迟 / `SCALAR_BOUND` 微内核采用 Zero-`TPipe` 静态 UB 视图覆写巨石 `TQue`/`TBuf` 单类 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R2/R4/R7, 06-PadV3Grad R8)
- **被覆写的 Layer 0 默认建议**：所有算子统一封装为单一 `OpClass` + `TPipe` + `TQue(depth=2)` + `TBuf`。
- **910B 实测结论**：单类巨石封装 + `TPipe` + 多 `TBuf`/`LocalTensor` 成员会将小 shape 调度膨胀至 `24.8 KB` 以上（击穿 16 KB L1I，`.text` 达 `413 KB`），标量占比高达 `55%–68%`。改用按 `tilingKey` 隔离的 Zero-`TPipe` 独立微内核（`LocalTensor<T>(TPosition::VECCALC, byteAddr, elemCount)` 编译为 3 条寄存器赋值），入口体积从 `24.8 KB` 降至 `4.4 KB`（空核 `796 B`），单核小 shape 提速 **`1.46×–1.76×`**。
- **硬边界**：
  - 阶段【上】0→1 跑通期仍推荐用 `TQue`/`TBuf` 快速保底过 Pass；进入阶段【中】且 `msprof` 确认 `SCALAR_BOUND` 或小 shape 热点时再切换 Zero-`TPipe`；
  - Zero-`TPipe` 微内核中**严禁**裸 `__ubuf__` 指针强转，且**严禁**调用内部依赖 `GetTPipePtr()` 的高层 API（`CreateVecIndex`、高层 `ReduceMax/Min/Sum`、经 `TSCM` 的 `DataCopy`、`GroupBarrier`），否则直接触发 **`ACL error 507035`**。

### [OVR-003] 延迟敏感路径直读 `const __gm__ TilingData*` 覆写 `GET_TILING_DATA_WITH_STRUCT` (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R4/R5, 06-PadV3Grad R8)
- **被覆写的 Layer 0 默认建议**：核入口一律调用 `GET_TILING_DATA_WITH_STRUCT` 宏。
- **源码与硅片实测**：CANN 9.1.0 `get_op_tiling.py` 将该宏展开为 `copy_gm_to_ubuf + set_flag/wait_flag(MTE2_S) + copy_data_align64 + pipe_barrier(PIPE_ALL)` 整套串行屏障。改用 `reinterpret_cast<const __gm__ <Op>TilingData*>(tiling)` 直接标量读取关键字段（保留顶部 `REGISTER_TILING_DEFAULT` 供框架注册元数据），单次调用省去 **`~0.5 µs`（`warm`）/`0.74–1.35 µs`（`first3`）**。

### [OVR-004] 连续 ACLNN 输入去掉 `op_def` 里的 `.AutoContiguous()` (`[L2 跨题铁律]` | 来源: 03-CTCLossV2, 06-PadV3Grad, 07-PReluGradUpdate)
- **被覆写的 Layer 0 默认建议**：`op_def` 模板常自动附带 `.AutoContiguous()`。
- **实测结论**：`.AutoContiguous()` 会让框架每次调用额外插入 Contiguous 设备侧任务；在 `07-PReluGradUpdate` 上去掉 5 处 `.AutoContiguous()` 后 `aclrtSynchronizeStream` 直接减少 **`~5 µs`（端到端 -20%）**，在 03/06/07 上全量验收 100% Pass。
- **适用边界**：仅对确认由连续内存传入的算子移除；若题目明确要求支持非连续 strided 视图输入，需逐例验证后再决定。

### [OVR-005] 严禁在 Host `TilingFunc` 中使用 `thread_local` 缓存平台信息 (`[L2 跨题铁律]` | 来源: 01-ConcatD v5, 07-PReluGradUpdate #2)
- **实测结论**：`TilingFunc` 会在平台编译/执行的不同上下文中被调用，`thread_local` 缓存的 `ubSize`/`coreNum` 在运行态可能错位，导致 **CANNJudge 5/5 全部 `Runtime Error`（`precision_ratio = 0`）**。
- **生效动作**：每次 `TilingFunc` 直接经 `platform_ascendc::PlatformAscendC(context->GetPlatformInfo())` 实时查询，不缓存。

### [OVR-006] Host 侧禁无保护 `InputsDataDependency` / `GetInputTensor()` 读值；仅允许 `ValueDepend(OPTIONAL)` + `nullptr` 双路径回退 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2, 09-StridedSliceGrad, 06-PadV3Grad R16)
- **实测结论**：在 CANNJudge 评测环境中，Host `InferShape`/`Tiling` 若无保护地强制调用 `InputsDataDependency` 或 `GetInputTensor()->GetData()` 读取运行时数据张量，极易取到空指针或非法地址，导致 **`ACL 561002`、`SIGSEGV(139)`、`std::bad_alloc`**。
- **生效动作**：默认一切依赖张量取值的切片计划（如 `BuildPlan`、`U = 2*max(target_lengths)+1`）一律下沉到 Kernel 侧读入 UB 计算；**仅当极小核受限于 Device 端元数据 HBM 标量读停顿（`~0.4–0.5 µs`）时**，允许探测 `op_def` 声明 `.ValueDepend(OPTIONAL)` + Host 端严格判空（`const auto* t = context->GetInputTensor(idx); if (t && t->GetData()) ...`）并强制保留完整 Device 侧回退路径与动态图验收。
