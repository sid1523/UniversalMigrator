#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
typedef struct H{size_t size;struct H*next;}H;
static char pool[4096];static H*freel;static size_t used;
static void*my(size_t n){n=(n+15)&~(size_t)15;for(H**p=&freel;*p;p=&(*p)->next)if((*p)->size>=n){H*h=*p;*p=h->next;return h+1;}H*h=(H*)(pool+used);used+=n+sizeof(H);h->size=n;return h+1;}
static void rel(void*p){H*h=(H*)p-1;h->next=freel;freel=h;}
typedef struct{void*data;int len,cap,sz;}vec;
static void push(vec*v,const void*e){if(v->len==v->cap){v->cap=v->cap?v->cap*2:2;v->data=realloc(v->data,(size_t)v->cap*v->sz);}memcpy((char*)v->data+v->len++*v->sz,e,v->sz);}
int main(void){char*a=my(10),*b=my(20);strcpy(a,"one");strcpy(b,"two");rel(a);char*c=my(12);printf("%d %s %zu\n",c==a,b,used);
 vec v={0,0,0,sizeof(double)};for(int i=0;i<9;i++){double d=i*1.5;push(&v,&d);}double s=0;for(int i=0;i<v.len;i++)s+=((double*)v.data)[i];printf("%g %d %d\n",s,v.cap,(int)offsetof(vec,cap));free(v.data);return 0;}
