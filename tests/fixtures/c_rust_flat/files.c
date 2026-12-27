#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
int main(void){FILE*f=fopen("t.txt","w");if(!f)return 1;fprintf(f,"line %d\n",1);fputs("second line that is long\n",f);fputc('x',f);fputc('\n',f);fprintf(f,"%d %lf %s\n",42,2.5,"word");fclose(f);
 f=fopen("t.txt","r");char b[10];while(fgets(b,sizeof b,f))printf("[%s]",b);printf(" eof=%d\n",!!feof(f));rewind(f);int c,n=0;while((c=fgetc(f))!=EOF)n+=c;printf("%d\n",n);
 fseek(f,0,SEEK_SET);char w[20];for(int i=0;i<3;i++)while((c=getc(f))!='\n');int a;double d;printf("%d ",fscanf(f,"%d %lf %19s",&a,&d,w));printf("%d %g %s\n",a,d,w);printf("%d\n",fscanf(f,"%d",&a));fclose(f);
 f=fopen("b.bin","wb+");int v[4]={1,2,3,0x0a0d1a};printf("%d ",(int)fwrite(v,4,4,f));fseek(f,4,SEEK_SET);int r[4]={0};printf("%d ",(int)fread(r,4,4,f));printf("%d %d %x %ld\n",r[0],r[1],r[2],ftell(f));fseek(f,-4,SEEK_END);fread(r,4,1,f);printf("%x\n",r[0]);fclose(f);
 f=fopen("b.bin","ab");fputc(7,f);fclose(f);f=fopen("b.bin","rb");fseek(f,0,SEEK_END);printf("%ld\n",ftell(f));fclose(f);errno=0;f=fopen("nope/none","r");printf("%d %d\n",f==NULL,errno);remove("b.bin");printf("%d\n",fopen("b.bin","rb")==NULL);fprintf(stderr,"err %d\n",3);
 int x,y;char s[8],q[8];printf("%d ",sscanf(" 12,0x1f:abc  z]","%d,%i:%3s %[^]]",&x,&y,s,q));printf("%d %d %s %s\n",x,y,s,q);printf("%d\n",sscanf("abc","%d",&x));printf("%d\n",sscanf("","%d",&x));return 0;}
