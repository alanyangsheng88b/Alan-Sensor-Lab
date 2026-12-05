# The following lines of boilerplate have to be in your project's
# CMakeLists in this exact order for cmake to work correctly
cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS components/Middlewares)
add_compile_options(-fdiagnostics-color=always)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
if(DIGUA_POSE_CANDIDATE)
    set(PROJECT_VER "3.0.0-alan-pose-rc1")
else()
    set(PROJECT_VER "1.0.0-phase1-win1")
endif()
project(space_groove)
