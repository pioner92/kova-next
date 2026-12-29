#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <dlfcn.h>
typedef uint64_t(*F)(uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t);
uint64_t rng=0x9e3779b97f4a7c15ULL;
uint64_t next(void){rng^=rng<<13;rng^=rng>>7;rng^=rng<<17;return rng;}
int main(int argc,char**argv){assert(argc==2);void*h=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);assert(h);F f=dlsym(h,"stress");assert(f);for(int t=0;t<40000;t++){uint64_t a[24];for(int i=0;i<24;i++)a[i]=next();uint64_t want=0;for(int i=0;i<24;i++){uint64_t p=a[i]*a[(i+7)%24];want^=(i%2==0?p+a[(i+13)%24]:a[(i+13)%24]-p);}assert(f(a[0],a[1],a[2],a[3],a[4],a[5],a[6],a[7],a[8],a[9],a[10],a[11],a[12],a[13],a[14],a[15],a[16],a[17],a[18],a[19],a[20],a[21],a[22],a[23])==want);}puts("PASS: 40000 x 24 scalar terms, wrapping add/sub, 24 ABI inputs");}
