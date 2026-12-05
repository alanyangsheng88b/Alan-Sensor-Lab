idf_component_register(
    REQUIRES fatfs sdmmc esp_driver_sdspi esp_driver_spi esp_psram spi_flash app_update BSP esp_wifi esp_event esp_netif nvs_flash json esp_timer mbedtls
    SRC_DIRS 
        "." 
        "APP" 
    INCLUDE_DIRS 
        "."
        "APP" )


if(DIGUA_POSE_CANDIDATE)
  target_compile_definitions(${COMPONENT_LIB} PRIVATE DIGUA_POSE_CANDIDATE=1)
endif()
