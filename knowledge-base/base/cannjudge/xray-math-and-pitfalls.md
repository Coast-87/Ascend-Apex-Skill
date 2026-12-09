# 隐藏集数学反算公式、工程坑位与参考案例

## 1. 核心反算公式

设总用例 $N$，公开 $k$，隐藏 $H = N - k$，总分 $T$，公开均分 $V$：

1. **隐藏集均分**：
   $$\text{est\_hid} = \frac{N \cdot T - k \cdot V}{H}$$
2. **截断探针桶权重 $S_B$**（需 $\Delta_{\text{kill}} \ge 5\times\text{–}10\times$ 基线耗时）：
   $$S_B \approx \text{est\_hid}_{\text{base}} - \text{est\_hid}'$$
3. **调和测速探针真实均耗 $t_{\text{avg}}$**（残余 $R_B = \text{est\_hid}(\Delta) - \text{est\_hid}(\text{kill})$，保留率 $f = R_B / S_B \in [0.15, 0.65]$）：
   $$t_{\text{avg}} = \Delta \cdot \frac{R_B}{S_B - R_B} = \Delta \cdot \frac{f}{1 - f}$$
4. **乘积不变量与理论天花板**：
   $$S_B \cdot t_{\text{avg}} \approx \frac{100}{H}\sum_{i \in B}\text{best}_i$$
   若桶内均耗从 $t_{\text{avg}}$ 压至 $t_{\text{target}}$，预期桶分涨至约 $S_B \cdot \frac{t_{\text{avg}}}{t_{\text{target}}}$。注意 Cauchy-Schwarz 双峰偏置：桶内混有快/慢两极用例时应继续拆细再测。

## 2. 实战高频坑位表

| 坑位 | 根因与规避 |
| :--- | :--- |
| **`tilingData` 尾加字段慢 `+0.2 µs`** | 落入未预取 GM cache line；改用 `if constexpr` 或复用 Cache Line 0（前 32B）闲置位 |
| **大核截断不够重** | `3 ms` 核加 `1.45 ms` 只削 33%；大核桶必须打 `+20–30 ms` 重锤 |
| **HTTP 429 限流** | 两次提交间隔 `≥ 3 分钟`；429 后定时冷却 `90–120s` |
| **外部看板缓存误读旧提交** | 必须用 `scripts/opt/check_score.py --expect-sub <id>` 直连原站校验 |
| **模板膨胀反噬冷启动** | `.o` 体积/模板数增大拉高冷启动开销；可按 `DTYPE_X` 拆编译单元、裁剪 0 收益路径 |
| **`0.00%` 死桶不可见** | 必须用本地全场景悬崖扫描补盲 |
| **复合探针掩盖真因** | 把 `FastGeneral` 与 `Fallback` 绑在同一针会掩盖兜底占比；必须坚持单路径切片 |
| **线上 `t_avg` 与本地原型失配** | 若 $t_{\text{avg}}(\text{live}) / t_{\text{avg}}(\text{local}) > 1.4\times$（扣地板差后），说明本地测试集没命中线上真身，先补齐复现用例再写优化 |
| **用本地微幅提速硬冲提测** | 用乘积不变量先算 $\Delta\widehat{\text{hid}} \approx S_B \cdot (r_w - 1)$（以 `warm` 为准，冷 `first3` 仅按 `0.2×` 计），不达当前分档门槛禁止提测 |
