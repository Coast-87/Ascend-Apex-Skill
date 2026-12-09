# {{OP_NAME}} — 评测口径、`ref-tbe` 上界与隐式集法医画像

## 1. 算子语义与输入输出签名
- **核心数学/数据语义**：*(对照 `problem.md` 与 `ref-tbe/` 填写)*
- **特殊值与边界要求**：*(空张量 / NaN / ±Inf / ±0 / 越界截断 / 舍入顺序)*
- **全部合法 `dtype` / `format` 组合**：*(对照 `ref-tbe/tbe/kernel/config/ascend910b/*.json`)*

## 2. `ref-tbe` 硬件硬上界（约束评测集合法范围）
- 来源文件：`ref-tbe/...`
- 关键约束：*(提取 `check_supported` 中的维长上限、UB 组合不等式、format 条件)*

## 3. 计时口径锚定与榜单权重反推
- **计时口径**：`µs`（`msprof` 纯 Kernel `Task Duration`，3 次均值）；
- **`samples/case.json` 本地 `msprof` 锚点**：*(首次测得后填入)*；
- **公开 5 例 vs 隐藏 45 例差分观察**：*(每轮由 `diff_judge_score.py` 反推更新)*。
