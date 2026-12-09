set(ETP_PROFILE_JSON "${CMAKE_CURRENT_LIST_DIR}/profiles/waveshare-matrix-reference-v1.json")
set(ETP_PROFILE_HEADER "${CMAKE_CURRENT_BINARY_DIR}/generated/etp_reference_profile.h")
idf_build_get_property(ETP_PROFILE_PYTHON PYTHON)
execute_process(
    COMMAND "${ETP_PROFILE_PYTHON}" "${CMAKE_CURRENT_LIST_DIR}/generate_profile.py"
        "${ETP_PROFILE_JSON}" "${ETP_PROFILE_HEADER}"
    RESULT_VARIABLE ETP_PROFILE_RESULT
)
if(NOT ETP_PROFILE_RESULT EQUAL 0)
    message(FATAL_ERROR "Failed to generate canonical reference board profile")
endif()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${ETP_PROFILE_JSON}")
idf_component_register(SRCS "etp_board.c" INCLUDE_DIRS "include" "${CMAKE_CURRENT_BINARY_DIR}/generated")
