# 阶段【上】：0 → 1 算子跑通与基线建立

> **目标**：把任意新题（或重构破功题）以最快、最稳的速度做到**语义与内置 TBE 100% 对齐、本地泛化/边界全绿、首次提测拿 Pass 基线**。

---

## Step 1：题目剖析与 `ref-tbe` 硬件上界测绘
1. 阅读 `<op-dir>/problem.md`、`<op-dir>/problem.json`（确认 `problemId`、用例数、`cann_version = 9.1.0`、比较口径是否为逻辑值）。
2. 阅读 `<op-dir>/ref-tbe/`（尤其是 `check_supported`、`op_select_format`、`kernel/config/ascend910b/*.json`）：
   - 提取全部合法 `dtype` / `format` 组合及可选输入（`OPTIONAL`）；
   - 提取内置 TBE 的硬件硬上界（直接约束评测集合法 shape 空间，见 `JF-004`）；
   - 核对所有特殊值语义：空张量、`NaN` / `±Inf` 传播（如 `-inf - (-inf) = NaN`）、`±0`、舍入顺序（如量化先加 `zero_point` 再 `CAST_RINT`）、越界截断。
3. 运行自适应建库脚本初始化 Layer 2 知识库，把上述信息写入 `<op-dir>/kb/01-forensics.md`：
   ```bash
   python3 <skill_root>/scripts/kb/kb_manager.py init-op --op-dir <op-dir>
   ```

## Step 2：工程形态程序化识别与只读模板保护
1. **程序判定形态**（仅非比赛模板工程或需静态安全扫描时执行）：
   ```bash
   python3 <skill_root>/scripts/dev/op_helper.py --check
   ```
   - 若目录下存在 `op_host/` 或 `op_kernel/` 且为 CANNJudge `kernel-project` 模板：检查 `.cannjudge-project.json` 的 `editable` 清单，**只读模板文件（`build.sh`/`CMakeLists.txt`/`examples/`/`samples/`/`tests/ut/`）一个字都不要改**！
   - 若为自建直调/自定义工程缺脚手架：可运行 `op_helper.py` 自动从 `knowledge-base/base/ascendc/sampleproject/` 补齐（严禁修改 CANN SDK 安装目录）。
2. **环境加载铁律**：构建前必须 `source /usr/local/Ascend/cann-9.1.0/set_env.sh`（严禁依赖模板里的 8.5.0 兜底路径）。

## Step 3：0→1 安全编码规范（按需查阅 Layer 0 + 严守跨算子红线）
按需从 `knowledge-base/base/ascendc/` 查阅：
- API 签名：`ascendc-api-signatures.md`
- 自定义算子规范：`ascendc-custom-op-rules.md`
- 算子范式选型：`ops-design-paradigms/SKILL.md`
- Tiling 与 UB 预算：`ascendc-tiling-design/SKILL.md`（UB 容量一律运行期经 `GetCoreMemSize` 查询，严禁硬编码）

**必须从第一版就遵守的 10 条避坑铁律**：
1. **搬运与缓冲**：0→1 阶段可先用 `TQue(depth=2)` + `TBuf` 保底跑通（每次 `AllocTensor` 必配 `FreeTensor`，含所有提前 `return` 分支，防 300s 死锁）；
2. **AIV 事件与同步**：手动 `SetFlag/WaitFlag` **仅用 `EVENT_ID0`/`EVENT_ID1`**（`HW-005`）；`PipeBarrier<PIPE_ALL>` 不管 MTE↔Scalar；`SyncAll()` 后严禁标量直读 workspace（`HW-006`）；
3. **入口核类型**：910B CANN 9.1.0 直接采用 `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIV_1_0)` + `SetSyncBaseAddr(0)`（`OVR-001`）；
4. **UB 保留区红线**：凡用 `Select(VSEL_TENSOR_SCALAR_MODE)`，UB 预算锁死 `ubSize - 8192`（`< 184 KB`，`HW-003`）；
5. **指令对齐与限制**：`Compares` `count * sizeof(T)` 必为 256B 倍数（`HW-009`）；`ReduceMax/Min` `<= 255 repeats` 且 scratch 隔 `>= 256` floats；
6. **`bf16` 标量规避**：不写 `bf16` 标量 cast（`HW-010`）；
7. **非对齐与尾块**：32B 对齐独占写入，非对齐/尾块统一 `DataCopyPad`；全局地址与元素计数保留 64 位，防 `uint32` 字节 stride 截断；
8. **Host 侧三禁**：禁 `InputsDataDependency`/`GetInputTensor()` 读数据依赖值（下沉 Kernel UB，`OVR-006`）；禁 `thread_local` 缓存平台信息（`OVR-005`）；多 dtype 组合必用 `DataTypeForBinQuery` 收敛二进制防编译超时（`HW-013`）；
9. **清理无用开销**：确认连续输入时去掉 `op_def` 冗余 `.AutoContiguous()`（`OVR-004`）；
10. **无调试残留**：核内禁 `std::min/max`/Host 浮点库，提测前清零所有强制 `tilingKey` 或探针宏。

## Step 4：0→1 泛化自验与原生 TBE 交叉对拍
1. **平台样例必过**：`DEVICE_ID=<id> bash code/build.sh -j16 -e` → `PASSED`（先确认 `ASCEND_CUSTOM_OPP_PATH` 指向刚编出的 vendor 包，防静默回退默认包）。
2. **防假 PASS 机制**：自验驱动在跑算子前对输出缓冲做**非零预毒化**，强检 `aclrtSynchronizeStream` 返回码，并改输入复跑确认输出随输入变化；若遇 `libnnopbase` 跨调用崩溃，改为逐例独立进程（`JF-005`）。
3. **泛化矩阵覆盖**：全合法 `dtype` × `rank` × 素数/非对齐维 × 空张量 × 大张量 × 极端数值（`0/-0/subnormal/overflow/NaN/±Inf`）。
4. **最强黄金证据**：优先用 `aclopCompileAndExecute("<OpName>", ...)` 跑真机内置 TBE 与自研算子逐位/按 `rtol/atol` 交叉对拍；顺手用 `msprof` 测 `samples/case.json` 拿到 `Task Duration (µs)` 锚点。
5. **排障路由**：遇 `507035`/`Trap` 读 `base/ascendc/ascendc-crash-debug/SKILL.md`；遇 300s 卡死读 `base/ascendc/ascendc-sync-audit/SKILL.md`；遇 `0x31` 立刻查 `HW-004`（4 KB 栈溢出）。

## Step 5：首次提测建基线 + Top-50 差距体检（Gap Blueprint）
1. 本地全绿后转入 [03-stage-down-submit-evolve.md](./03-stage-down-submit-evolve.md)，经用户同意完成首次提测拿到基线 Pass；
2. **首过即体检（不等撞墙）**：立刻跑 `scripts/opt/check_score.py --project-dir <op-dir> --top 50` 对比 `#50` / `#10` 的 `vis_avg` 与 `est_hid`，结合 `msprof` 六单元耗时直接判定进入**跃迁轨（`gap > 1.8×`）**、**定权轨**还是**打磨轨**，并输出首轮架构跃迁蓝图。
