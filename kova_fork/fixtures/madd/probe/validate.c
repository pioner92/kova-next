#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <dlfcn.h>
uint64_t rng=0x9e3779b97f4a7c15ULL;
uint64_t next(void){rng^=rng<<13;rng^=rng>>7;rng^=rng<<17;return rng;}
typedef uint32_t(*Dec)(uint32_t,uint32_t);
typedef uint64_t(*Byte)(uint64_t,uint8_t,uint32_t);
typedef int64_t(*Signed)(int64_t,int64_t,int64_t);
typedef uint64_t(*U64)(uint64_t,uint64_t,uint64_t);
typedef uint32_t(*U32)(uint32_t,uint32_t,uint32_t);
typedef int32_t(*I32)(int32_t,int32_t,int32_t);
typedef int64_t(*I64)(int64_t,int64_t,int64_t);
typedef uint16_t(*U16)(uint16_t,uint16_t,uint16_t);
typedef uint64_t(*Dup)(uint64_t,uint64_t);
typedef uint64_t(*Hash)(const uint8_t*,size_t);
typedef float(*F32)(float,float,float);
int main(int argc,char**argv){assert(argc==2);void*h=dlopen(argv[1],RTLD_LOCAL|RTLD_NOW);if(!h){puts(dlerror());return 2;}Dec dec=dlsym(h,"decimal"); Byte byte=dlsym(h,"byte_scan_step");Signed sg=dlsym(h,"signed_numeric");U64 add=dlsym(h,"wrapping_add"),left=dlsym(h,"mul_left_sub"),two=dlsym(h,"two_uses");U32 sub=dlsym(h,"wrapping_sub");F32 fl=dlsym(h,"float_cancel");I32 si32=dlsym(h,"wrap_i32");I64 si64=dlsym(h,"wrap_i64");U16 narrow=dlsym(h,"wrap_u16");Dup dup=dlsym(h,"duplicate_prod");Hash hash=dlsym(h,"hash_scan");assert(dec&&byte&&sg&&add&&sub&&left&&two&&fl&&si32&&si64&&narrow&&dup&&hash);for(int i=0;i<20000;i++){uint32_t a=next()%10000002,b=next()%13;assert(dec(a,b)==(a<=9999999&&b<=9?a*10+b:0));uint64_t acc=next()%1000000000100ULL;uint8_t x=next();uint32_t w=next()%65538;assert(byte(acc,x,w)==(acc<=1000000000000ULL&&w<=65535?acc+(uint64_t)x*w:0));int64_t sa=(int64_t)(next()%200003)-100001,sb=(int64_t)(next()%200003)-100001,sc=(int64_t)(next()%20000000003ULL)-10000000001LL;assert(sg(sa,sb,sc)==(sa>=-100000&&sa<=100000&&sb>=-100000&&sb<=100000&&sc>=-10000000000LL&&sc<=10000000000LL?sc-sa*sb:0));uint64_t u=next(),v=next(),c=next();assert(add(u,v,c)==u*v+c);assert(sub(u,v,c)==(uint32_t)c-(uint32_t)u*(uint32_t)v);assert(left(u,v,c)==u*v-c);assert(two(u,v,c)==((u*v+c)^(u*v)));assert((uint32_t)si32((int32_t)u,(int32_t)v,(int32_t)c)==(uint32_t)u*(uint32_t)v+(uint32_t)c);assert((uint64_t)si64((int64_t)u,(int64_t)v,(int64_t)c)==c-u*v);assert(narrow(u,v,c)==(uint16_t)((uint32_t)(uint16_t)u*(uint16_t)v+(uint16_t)c));assert(dup(u,v)==u*v+u*v);}uint8_t data[1024];for(size_t n=0;n<=sizeof data;n++){uint64_t want=0;for(size_t i=0;i<n;i++){data[i]=next();want=want*1099511628211ULL+data[i];}assert(hash(data,n)==want);}assert(dec(9999999,9)==99999999);assert(dec(UINT32_MAX,9)==0);assert(byte(1000000000000ULL,255,65535)==1000016711425ULL);assert(byte(UINT64_MAX,255,65535)==0);assert(sg(-100000,100000,10000000000LL)==20000000000LL);assert(sg(INT64_MIN,1,1)==0);assert(add(UINT64_MAX,UINT64_MAX,UINT64_MAX)==0);assert(sub(UINT32_MAX,UINT32_MAX,0)==UINT32_MAX);assert(fl(4097.0f,4097.0f,-16785408.0f)==0.f);puts("PASS: 20000 x 11 differential cases + 1025 varied byte scans, boundaries and float double-rounding");}
