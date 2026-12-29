#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <stdio.h>
#include <dlfcn.h>
#include <time.h>
uint64_t tns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC_RAW,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
typedef uint64_t(*H)(const uint8_t*,size_t);
uint64_t c_hash(const uint8_t*p,size_t n){uint64_t h=0;for(size_t i=0;i<n;i++)h=h*1099511628211ULL+p[i];return h;}
volatile uint64_t sink;
int main(int argc,char**argv){assert(argc==3);void* h0=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL),*h1=dlopen(argv[2],RTLD_NOW|RTLD_LOCAL);assert(h0&&h1);H f[3]={dlsym(h0,"hash_scan"),dlsym(h1,"hash_scan"),c_hash};assert(f[0]&&f[1]);size_t n=1024*1024;uint8_t*p=malloc(n);assert(p);uint32_t x=1;for(size_t i=0;i<n;i++){x^=x<<13;x^=x>>17;x^=x<<5;p[i]=x;}for(int k=0;k<3;k++)assert(f[k](p,n)==c_hash(p,n));for(int t=0;t<7;t++)for(int k=0;k<3;k++){int a=(t+k)%3;uint64_t s=tns(),acc=0;for(int rep=0;rep<12;rep++)acc+=f[a](p,n);sink=acc;printf("hash,%d,%d,%.3f ms\n",a,t,(tns()-s)/1e6);}free(p);}
