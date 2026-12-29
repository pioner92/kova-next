#include <stdint.h>
#include <stdlib.h>
#include <assert.h>
#include <dlfcn.h>
typedef uint32_t(*Chk)(uint32_t,uint32_t,uint32_t);
int main(int argc,char**argv){assert(argc==3);void*h=dlopen(argv[1],RTLD_LOCAL|RTLD_NOW);assert(h);Chk f=dlsym(h,"checked_math");assert(f);if(argv[2][0]=='m')return (int)f(UINT32_MAX,2,0);if(argv[2][0]=='a')return (int)f(UINT32_MAX,1,1);return f(4,5,6)!=26;}
