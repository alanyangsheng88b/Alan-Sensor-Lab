#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef struct {char key[48];uint32_t offset,count;} pr_index_t;
static int pr_findkey(const pr_index_t*rows,size_t count,const char*q){size_t lo=0,hi=count;while(lo<hi){size_t m=lo+(hi-lo)/2;int cmp=strcmp(q,rows[m].key);if(!cmp)return (int)m;if(cmp<0)hi=m;else lo=m+1;}return -1;}
