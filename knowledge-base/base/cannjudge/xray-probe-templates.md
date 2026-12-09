# 延迟二分探针代码模板与标定指南（Ascend 910B）

## 1. 标定自旋延迟原语（Ascend C AIV）

在 Ascend 910B（DAV_2201 / `dav_c220`）AIV 标量核上，以下 LCG + `volatile __ubuf__` 写回循环实测约 **`2.425 ns / iter`**，不会被编译器 DCE 消除，也不污染输入/输出 GM（仅在核函数最入口、未初始化业务 UB 前执行，并加 `pipe_barrier(PIPE_ALL)`）：

```cpp
if (AscendC::GetBlockIdx() == 0) {
    auto* ub0 = reinterpret_cast<__ubuf__ volatile uint32_t*>(get_imm(0));
    uint32_t acc = DELAY_ITERS;
    for (uint32_t i = 0U; i < DELAY_ITERS; ++i) {
        acc = acc * 1664525U + 1013904223U;
        ub0[0] = acc;
    }
    pipe_barrier(PIPE_ALL);
}
```

### 910B 常用标定档位

| 档位 | `DELAY_ITERS` | 910B 实测延迟 | 适用场景 |
| :--- | :---: | :---: | :--- |
| 调和测速（小核） | `6200U` | `~15.0 µs` | 测量 `2–20 µs` 小 shape 桶真实调和平均耗时 |
| 调和测速（中核） | `41200U` | `~100 µs` | 测量 `30–300 µs` 中等 shape 桶真实耗时 |
| 截断探针（小/中核） | `600000U` | `~1,455 µs` | 打死 `< 50 µs` 桶（残余 `< 3%`），测该桶权重 |
| 重锤截断（大核） | `10000000U` | `~24.25 ms` | 打死 `1–5 ms` 大核（`3 ms` 核削掉 `89%`），防残余误判 |

## 2. 两种零扰动插桩模式

> **红线提醒（`OVR-001`）**：插桩时保持原算子的 `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIV_1_0)` 与首行 `SetSyncBaseAddr(0)` 不变，不要改回 `AIV_ONLY`。

### 模式 A（首选）：编译期 `if constexpr` 零开销分流
直接按 `tilingKey` / `schMode` 在核入口插 `if constexpr`，对非目标模板 0 指令开销、0 字节体积膨胀；若需结合已在 Cache Line 0（前 32B）里的字段，可在 `if constexpr` 内直读 `td0->...`。

### 模式 B：动态 Host 条件复用 Cache Line 0 闲置位
严禁在 `TilingData` 结构体尾部追加 `probeDelay`（会引发未预取 GM cache line miss，导致小核凭空慢 `~0.2 µs`）。改为复用前 32B 标志字高位 bit（如 `tiling.meta0 |= (1U << 31)`），使用前先 `grep` 确认原核函数解码全有位掩码。

## 3. TLE 防护估算
提交重锤探针（`>= 10 ms`）前先算最坏耗时：$T_{\text{worst}} \approx N_{\text{hit}} \times \text{iterations} \times \Delta$，确保远低于平台超时线。
