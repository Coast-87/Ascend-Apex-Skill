# ----------------------------------------------------------------------------------------------------------
# op_kernel/CMakeLists.txt - 编译 AI Core 算子核函数
# 匹配 CANN 9.x 官方流程 (真机实测通过): KERNEL_DIR 自动发现核函数源文件
# (依赖 op_host 先执行 npu_op_code_gen 设置 auto_gen_path; 要构建的算子由 op_host OpDef 决定, 与文件名解耦)。
# ----------------------------------------------------------------------------------------------------------

if ("${CMAKE_BUILD_TYPE}x" STREQUAL "Debugx")
    npu_op_kernel_options(ascendc_kernels ALL OPTIONS -g -O0)
endif()

npu_op_kernel_sources(ascendc_kernels
    KERNEL_DIR ./
)

npu_op_kernel_library(ascendc_kernels
    SRC_BASE ${CMAKE_CURRENT_SOURCE_DIR}/
    TILING_LIBRARY cust_optiling
)

npu_op_package_add(${package_name}
    LIBRARY ascendc_kernels
)
