#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct node { char *key; int v; struct node *next; } node;
typedef struct { node **b; unsigned n, cap; } map;
static unsigned h(const char*s){unsigned x=5381;while(*s)x=((x<<5)+x)^*s++;return x;}
static void put(map*m,const char*k,int v){ node **p=&m->b[h(k)&(m->cap-1)]; while(*p){ if(!strcmp((*p)->key,k)){(*p)->v=v;return;} p=&(*p)->next; }
 *p=malloc(sizeof **p+strlen(k)+1); (*p)->key=(char*)(*p+1); strcpy((*p)->key,k); (*p)->v=v; (*p)->next=NULL; m->n++; }
static void del(map*m,const char*k){ node **p=&m->b[h(k)&(m->cap-1)]; while(*p&&strcmp((*p)->key,k)) p=&(*p)->next; if(*p){node*q=*p;*p=q->next;free(q);m->n--;} }
int main(void){ map m={calloc(8,sizeof(node*)),0,8}; char k[16]; for(int i=0;i<40;i++){sprintf(k,"k%d",i%25);put(&m,k,i);} for(int i=0;i<25;i+=3){snprintf(k,sizeof k,"k%d",i);del(&m,k);}
 long s=0; for(unsigned i=0;i<m.cap;i++) for(node*n=m.b[i];n;n=n->next) {printf("%s=%d ",n->key,n->v); s+=n->v;} printf("\n%u %ld\n",m.n,s);
 for(unsigned i=0;i<m.cap;i++){node*n=m.b[i];while(n){node*x=n->next;free(n);n=x;}} free(m.b); return 0; }
