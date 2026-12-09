# AddCustom 自定义算子工程

## 1. 算子描述
本工程实现逐元素加法（Element-wise Add）算子，作为昇腾 Ascend C 矢量算子的标准范例：
数据流（CopyIn → Compute → CopyOut）、TQue 双缓冲流水、DataCopyPad 尾块安全搬运、
int64 偏移防溢出、以及按数据类型分派模板实例，均在此范例中完整体现。
- **输入 1 (x1)**: 张量，Shape 任意，dtype ∈ {float32, float16, bfloat16}。
- **输入 2 (x2)**: 张量，Shape 与 `x1` 相同，dtype 与 `x1` 相同。
- **输出 (y)**: `y = x1 + x2`，Shape / dtype 与输入一致。

## 2. 工程目录结构
```
sampleproject/
├── CMakeLists.txt              # 顶级构建配置文件
├── README.md                   # 算子说明文档
├── op_host/                    # Host 侧代码（算子原型、Shape 推导、Tiling 切分）
│   ├── CMakeLists.txt
│   └── add_custom.cpp
├── op_kernel/                  # Kernel 侧代码（AI Core 核心计算实现）
│   ├── CMakeLists.txt
│   ├── add_custom_tiling.h
│   ├── tiling_key_add_custom.h
│   └── add_custom.cpp
└── harness/                    # 竞赛开发与测试脚手架（本地辅助工具，不参与比赛提交）
    ├── gen_golden.py           # 自动生成测试数据与 Golden
    ├── check_cleanliness.py    # 零调试代码自检脚本
    ├── pack_and_submit.py      # 白名单纯净打包并一键远程评测
    └── README.md
```

## 3. 支持的数据类型
- Float32 (单精度浮点)
- Float16 (半精度浮点)
- BFloat16

## 4. 核心范式要点
- **双缓冲**：`inQueueX1_/inQueueX2_/outQueueY_` 均为深度 2 的 `TQue`，让 CopyIn / Compute / CopyOut 三级流水重叠（铁律 1：搬运用 TQue 双缓冲，核内临时计算量才用 TBuf）。
- **尾块安全**：GM ↔ UB 一律 `DataCopyPad` + `DataCopyExtParams`，按实际字节数搬运，尾块自动补零 / 截断，杜绝 32B 越界写（铁律 3）。
- **防溢出**：所有 GM 偏移、总元素数均为 `int64_t`（RED-9）。
- **多核不踩踏**：每核区间按 32B 对齐切分，核间不共享 cacheline。
- **dtype 分派**：核函数入口按 `dtypeKey` 选择 `half / bfloat16_t / float` 模板实例（KERNEL-6/7：TilingKey 只编码精度，严禁 `TILING_KEY_IS` 宏）。
