# Minimal project that uses hil_console: built in CI for each console port.
cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../components")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# Only the components main needs (also required for the linux target).
idf_build_set_property(MINIMAL_BUILD ON)
project(console_demo)
