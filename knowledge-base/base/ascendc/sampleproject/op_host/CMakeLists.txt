# ----------------------------------------------------------------------------------------------------------
# op_host/CMakeLists.txt - Host 侧算子定义/原型/Tiling, 并驱动 opbuild 代码生成
# 匹配 CANN 9.x 官方 custom_op 宏流程 (真机实测通过):
#   npu_op_code_gen 设置全局 auto_gen_path (op_kernel 的 npu_op_kernel_sources 依赖它),
#   随后分别构建 ACLNN / GRAPH(proto) / TILING 三个库。
# 常见坑: 旧脚手架只写 npu_op_library(cust_optiling TILING ...) 而漏掉 npu_op_code_gen,
#         CANN 9.1.0 会在 op_kernel 配置阶段直接报 "auto_gen_path has not be set"。
# ----------------------------------------------------------------------------------------------------------

aux_source_directory(${CMAKE_CURRENT_SOURCE_DIR} ops_srcs)

# 关键: opbuild 代码生成, 设置全局 auto_gen_path
npu_op_code_gen(
    SRC ${ops_srcs}
    PACKAGE ${package_name}
    OUT_DIR ${ASCEND_AUTOGEN_PATH}
    JOIN_OP_DEF True
)

# ACLNN 接口库
file(GLOB autogen_aclnn_src ${ASCEND_AUTOGEN_PATH}/aclnn_*.cpp)
set_source_files_properties(${autogen_aclnn_src} PROPERTIES GENERATED TRUE)
npu_op_library(cust_opapi ACLNN
    ${autogen_aclnn_src}
)
target_compile_options(cust_opapi PRIVATE -fvisibility=hidden)

# 算子原型(GRAPH)库
file(GLOB group_proto_src ${ASCEND_AUTOGEN_PATH}/group_op_proto/*.cc)
file(GLOB proto_src ${ASCEND_AUTOGEN_PATH}/op_proto.cc)
set_source_files_properties(${group_proto_src} PROPERTIES GENERATED TRUE)
set_source_files_properties(${proto_src} PROPERTIES GENERATED TRUE)
npu_op_library(cust_op_proto GRAPH
    ${ops_srcs}
    ${group_proto_src}
    ${proto_src}
)
target_compile_options(cust_op_proto PRIVATE -fvisibility=hidden)

# Tiling 库
file(GLOB fallback_src ${ASCEND_AUTOGEN_PATH}/fallback_*.cpp)
set_source_files_properties(${fallback_src} PROPERTIES GENERATED TRUE)
npu_op_library(cust_optiling TILING
    ${ops_srcs}
    ${fallback_src}
)
target_compile_options(cust_optiling PRIVATE -fvisibility=hidden)

npu_op_package_add(${package_name}
    LIBRARY
        cust_optiling
        cust_opapi
        cust_op_proto
)
