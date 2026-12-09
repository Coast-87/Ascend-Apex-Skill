# ----------------------------------------------------------------------------------------------------------
# Sample Project: Custom Operator Project Template (CANN 9.x / ascend910b 实测通过)
# 一次构建同时产出:
#   1) 标准自定义算子包 (op_host 经 opbuild 生成 proto/aclnn/tiling, op_kernel 编译 AI Core 核)
#   2) test_op 直调冒烟驱动 (main_test.asc 直接 #include kernel, 与算子包解耦, 真机验证数值)
#
# 关键修复 (真机 CANN 9.1.0 踩坑):
#   * 必须在 find_package(ASC) 之前把 CMAKE_CXX_COMPILER 定下来, 否则 config.cmake 捕获到空的
#     ASCENDC_CMAKE_COMPILER, opbuild 生成的 ascendc_all_ops.make 里 `CXX :=` 为空 -> 静默不编译
#     -> op_build 读不到 .so 退出 1。这样既修好 opbuild, 又保留"先 find_package 再 project"的铁律6。
# ----------------------------------------------------------------------------------------------------------

cmake_minimum_required(VERSION 3.16.0)
set(CMAKE_ASC_ARCHITECTURES "dav-2201" CACHE STRING "Target architecture")
set(CMAKE_ASC_RUN_MODE "npu" CACHE STRING "npu or cpu")

# 关键: 在 find_package(ASC) 之前确定 host C++ 编译器, 供 opbuild 代码生成使用 (见顶部说明)
if(NOT CMAKE_CXX_COMPILER)
    find_program(_HOST_CXX NAMES g++ c++ aarch64-linux-gnu-g++)
    if(_HOST_CXX)
        set(CMAKE_CXX_COMPILER "${_HOST_CXX}")
    endif()
endif()

# 铁律6: 必须先 find_package(ASC REQUIRED), 才能在 project 中启用 ASC 语言
find_package(ASC REQUIRED)

project(sample_custom_prj LANGUAGES ASC CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT DEFINED CANNJUDGE_COMPILE_JOBS)
    set(CANNJUDGE_COMPILE_JOBS 4)
endif()

set(ASCEND_COMPUTE_UNIT ascend910b)
set(package_name custom)

npu_op_package(${package_name}
    TYPE RUN
    CONFIG
        INSTALL_PATH ${CMAKE_BINARY_DIR}
)

# 顺序固定: op_host 先跑 (npu_op_code_gen 设置 auto_gen_path), op_kernel 再按其自动发现核函数
add_subdirectory(op_host)
add_subdirectory(op_kernel)

# 直调测试驱动 test_op (端到端真机数值验证; 兼容 RemoteServer.py / run.sh)
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/main_test.asc")
    add_executable(test_op main_test.asc)
    target_include_directories(test_op PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}
        ${CMAKE_CURRENT_SOURCE_DIR}/op_kernel
        ${CMAKE_CURRENT_SOURCE_DIR}/op_host
    )
    target_compile_options(test_op PRIVATE
        $<$<COMPILE_LANGUAGE:ASC>:--npu-arch=${CMAKE_ASC_ARCHITECTURES}>)
    target_link_libraries(test_op PRIVATE
        tiling_api register platform unified_dlog dl m graph_base ascendcl)
endif()
