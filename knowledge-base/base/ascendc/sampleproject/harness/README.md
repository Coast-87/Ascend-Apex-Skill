# Harness 竞赛开发脚手架说明

本目录是专为自定义算子工程打造的**本地开发辅助与自动化脚手架**，用于解决以下痛点：
1. 比赛没有给 `run.sh`，不知道怎么生成测试数据和验证正确性。
2. 提交前担心残留 `printf` 或非法语法导致远端编译报错。
3. 手动打包容易把本地 `.bin`、日志或临时脚本误传到服务器导致环境污染。

> ⚠️ **注意**：本 `harness/` 目录属于开发者辅助套件，在运行打包工具时会被**自动白名单过滤**，绝不会被打入最终提交的代码包。

---

## 🛠️ 工具清单

| 脚本文件 | 功能说明 | 使用命令 |
|---|---|---|
| `gen_golden.py` | 自动生成测试输入与 PyTorch / NumPy 标准真值（.bin） | `python harness/gen_golden.py --hin 4 --win 4` |
| `check_cleanliness.py` | 静态扫描 `op_host` 和 `op_kernel`，确保 100% 无 debug 代码 | `python harness/check_cleanliness.py` |
| `pack_and_submit.py` | 白名单纯净打包并一键提交到远端 Ascend 服务器执行测试 | `python harness/pack_and_submit.py` |

---

## 🚀 极简开发工作流（换算子仅需 3 步）

当比赛需要实现一个新的算子时：

### 第一步：修改数据契约与切分
1. 打开 `op_kernel/<op>_tiling.h`，定义新算子所需的 POD 结构体。
2. 打开 `op_host/<op>.cpp`，在 `TilingFunc` 中计算 `blockDim` 和切分参数并写入 `tilingData`。

### 第二步：编写 AI Core 核心算法
1. 打开 `op_kernel/<op>.cpp`，在 `Compute` 中实现新算子的向量计算逻辑。
2. 保持 32 字节对齐规则，不要添加任何 `printf`。

### 第三步：一键自检与打包提交
在工程根目录直接执行：
```bash
python harness/pack_and_submit.py --server http://127.0.0.1:8081
```
脚手架将自动完成：
1. 静态自检代码纯净度（若有违规打印会立即报错指出行号）。
2. 将 `op_host/`、`op_kernel/`、`CMakeLists.txt` 打包为纯净的 `submission.zip`。
3. 提交到远程服务器并在终端打印实时评测日志。
