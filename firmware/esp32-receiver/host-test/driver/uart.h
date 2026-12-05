#pragma once
#include <stddef.h>
#define UART_NUM_0 0
int uart_driver_install(int,int,int,int,void*,int);
int uart_read_bytes(int,void*,unsigned,int);
int uart_write_bytes(int,const void*,size_t);
