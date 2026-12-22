"""Target runtime fragments for managed values and parallel map."""



C_MANAGED_HEAD=r"""
#include <string.h>
#include <stddef.h>
typedef struct Array { int64_t n,cap; int64_t *p; } *Arr;
typedef struct Obj { void *p; int array; int marked; struct Obj *next; } Obj;
typedef struct Frame { const void **roots; size_t n; struct Frame *prev; } Frame;
#ifdef __cplusplus
#define MIG_MANAGED_LOCAL thread_local
#else
#define MIG_MANAGED_LOCAL _Thread_local
#endif
static MIG_MANAGED_LOCAL Obj *heap;
static MIG_MANAGED_LOCAL Frame *frames;
static MIG_MANAGED_LOCAL size_t live, peak, collections, next_collection=32;
#undef MIG_MANAGED_LOCAL
static void push(Frame *f,const void **roots,size_t n) {f->roots=roots; f->n=n; f->prev=frames; frames=f;}
static void pop(Frame *f) {if(frames!=f) trap(); frames=f->prev;}
typedef struct { Obj **slots; size_t mask; } RootIndex;
static size_t root_index_slot(RootIndex index,const void *pointer) {
    uintptr_t address=(uintptr_t)pointer;
    size_t key=(size_t)((address ^ (address>>16)) * (uintptr_t)0x9e3779b1u);
    size_t at=(key ^ (key>>13)) & index.mask;
    while(index.slots[at] && index.slots[at]->p!=pointer) at=(at+1)&index.mask;
    return at;
}
static RootIndex index_roots(void) {
    if(live>SIZE_MAX/2)trap();
    size_t capacity=8;
    while(capacity<live*2){
        if(capacity>SIZE_MAX/2)trap();
        capacity*=2;
    }
    if(capacity>SIZE_MAX/sizeof(Obj*))trap();
    RootIndex index={(Obj**)calloc(capacity,sizeof(Obj*)),capacity-1};
    if(!index.slots)trap();
    for(Obj *o=heap;o;o=o->next)index.slots[root_index_slot(index,o->p)]=o;
    return index;
}
static Obj *find_root(RootIndex index,const void *pointer) {
    return pointer ? index.slots[root_index_slot(index,pointer)] : NULL;
}
"""


C_MANAGED_RELEASE=r"""
static void release(Obj *o) {if(o->array) free(((Arr)o->p)->p); free(o->p); free(o);}
"""


C_MANAGED_SWEEP=r"""
static void sweep(void) {
    Obj **p=&heap;
    while(*p) {
        Obj *o=*p;
        if(!o->marked){*p=o->next;release(o);--live;}
        else{o->marked=0;p=&o->next;}
    }
    size_t increment=live/2>32?live/2:32;
    next_collection=live>SIZE_MAX-increment?SIZE_MAX:live+increment;
    ++collections;
}
"""


C_MANAGED_COLLECT=r"""
static void gc(void) {
    RootIndex index=index_roots();
    for(Frame *f=frames;f;f=f->prev) for(size_t i=0;i<f->n;i++){
        Obj *object=find_root(index,f->roots[i]);
        if(object)object->marked=1;
    }
    free(index.slots);
    sweep();
}
"""


C_MANAGED_TAIL=r'''static void gc_tick(void){if(live>=next_collection)gc();}
static void cleanup(void){while(heap){Obj *o=heap;heap=o->next;release(o);}if(getenv("MIG_GC_STATS"))fprintf(stderr,"peak=%zu collections=%zu\n",peak,collections);}
static void *alloc_obj(size_t n,int arr){void *p=malloc(n?n:1);Obj *o=(Obj*)malloc(sizeof(Obj));if(!p||!o)trap();o->p=p;o->array=arr;o->marked=0;o->next=heap;heap=o;if(++live>peak)peak=live;return p;}
static Arr make_arr(const int64_t *p,int64_t n){if(n<0 || (uint64_t)n>SIZE_MAX/sizeof(int64_t))trap();Arr a=(Arr)alloc_obj(sizeof(*a),1);a->n=n;a->cap=n;a->p=n?(int64_t*)malloc((size_t)n*sizeof(int64_t)):NULL;if(n&&!a->p)trap();if(n){if(p)memcpy(a->p,p,(size_t)n*sizeof(int64_t));else memset(a->p,0,(size_t)n*sizeof(int64_t));}return a;}
static int64_t idx(Arr a,int64_t i){if(i<0)i+=a->n;if(i<0||i>=a->n)trap();return a->p[i];}
static void store(Arr a,int64_t i,int64_t v){if(i<0)i+=a->n;if(i<0||i>=a->n)trap();a->p[i]=v;}
static void append(Arr a,int64_t v){if(a->n==a->cap){if(a->cap>INT64_MAX/2)trap();int64_t cap=a->cap?a->cap*2:4;if((uint64_t)cap>SIZE_MAX/sizeof(int64_t))trap();int64_t *p=(int64_t*)realloc(a->p,(size_t)cap*sizeof(int64_t));if(!p)trap();a->p=p;a->cap=cap;}a->p[a->n++]=v;}
static int64_t alen(Arr a){return a->n;}
static int64_t slen(const char *s){int64_t n=0;while(*s){if(((unsigned char)*s&0xc0)!=0x80)++n;++s;}return n;}
static const char *cat(const char *a,const char *b){size_t x=strlen(a),y=strlen(b);if(y==SIZE_MAX||x>SIZE_MAX-y-1)trap();char *s=(char*)alloc_obj(x+y+1,0);memcpy(s,a,x);memcpy(s+x,b,y+1);return s;}
static int seq(const char *a,const char *b){return strcmp(a,b)==0;}
static double float_div(double a,double b){if(b==0.0)trap();return a/b;}
'''


JAVA_MANAGED='''    static long idx(java.util.ArrayList<Long> a,long i){if(i<0)i+=a.size();if(i<0||i>=a.size())throw new IndexOutOfBoundsException();return a.get((int)i);}
    static void store(java.util.ArrayList<Long> a,long i,long v){if(i<0)i+=a.size();if(i<0||i>=a.size())throw new IndexOutOfBoundsException();a.set((int)i,v);}
    static void append(java.util.ArrayList<Long> a,long v){a.add(v);}
    static long alen(java.util.ArrayList<Long> a){return a.size();}
    static java.util.ArrayList<Long> make_list(long... vs){java.util.ArrayList<Long> a=new java.util.ArrayList<>();for(long v:vs)a.add(v);return a;}
    static long slen(String s){return s.codePointCount(0,s.length());}
    static String cat(String a,String b){return a+b;}
    static boolean seq(String a,String b){return a.equals(b);}
    static double float_div(double a,double b){if(b==0.0)throw new ArithmeticException();return a/b;}
'''


CSHARP_MANAGED='''    private static int list_index(List<long> a, long i) {
        if (i < 0) i += a.Count;
        if (i < 0 || i >= a.Count) throw new IndexOutOfRangeException();
        return (int)i;
    }
    private static long idx(List<long> a, long i) => a[list_index(a, i)];
    private static void store(List<long> a, long i, long v) => a[list_index(a, i)] = v;
    private static void append(List<long> a, long v) => a.Add(v);
    private static long alen(List<long> a) => a.Count;
    private static long range_advance(long i, long step, long stop) {
        try { return checked(i + step); } catch (OverflowException) { return stop; }
    }
'''


C_PARALLEL=r'''
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <process.h>
#elif defined(__APPLE__) /* no C11 threads there */
#include <pthread.h>
#else
#include <threads.h>
#endif
typedef struct Task { int64_t (*f)(int64_t); int64_t (*f2)(int64_t,int64_t); Arr a,b,other; int64_t lo,hi; } Task;
static void task_apply(void *p) {
    Task *t = (Task *)p;
    for (int64_t i = t->lo; i < t->hi; ++i) t->b->p[i] = t->f2 ? t->f2(t->a->p[i],t->other->p[i]) : t->f(t->a->p[i]);
}
#ifdef _WIN32
typedef HANDLE MigThread;
static unsigned __stdcall task_run(void *p) { task_apply(p); return 0; }
static void task_start(MigThread *id, Task *task) {
    uintptr_t handle = _beginthreadex(NULL, 0, task_run, task, 0, NULL);
    if (!handle) trap();
    *id = (HANDLE)handle;
}
static void task_join(MigThread id) {
    if (WaitForSingleObject(id, INFINITE) != WAIT_OBJECT_0 || !CloseHandle(id)) trap();
}
#elif defined(__APPLE__)
typedef pthread_t MigThread;
static void *task_run(void *p) { task_apply(p); return NULL; }
static void task_start(MigThread *id, Task *task) {
    if (pthread_create(id, NULL, task_run, task)) trap();
}
static void task_join(MigThread id) {
    if (pthread_join(id, NULL)) trap();
}
#else
typedef thrd_t MigThread;
static int task_run(void *p) { task_apply(p); return 0; }
static void task_start(MigThread *id, Task *task) {
    if (thrd_create(id, task_run, task) != thrd_success) trap();
}
static void task_join(MigThread id) {
    int result;
    if (thrd_join(id, &result) != thrd_success || result) trap();
}
#endif
static Arr parallel_map_common(int64_t(*f)(int64_t),int64_t(*f2)(int64_t,int64_t),Arr a,Arr other,int workers){
    int64_t n=other && other->n<a->n?other->n:a->n;
    Arr b=make_arr(NULL,n);if(!n)return b;
    if(n<workers)workers=(int)n;Task tasks[32];MigThread ids[32];
    int64_t q=n/workers,r=n%workers,lo=0;
    for(int i=0;i<workers;++i){tasks[i].f=f;tasks[i].f2=f2;tasks[i].a=a;tasks[i].other=other;tasks[i].b=b;tasks[i].lo=lo;lo+=q+(i<r);tasks[i].hi=lo;task_start(&ids[i],&tasks[i]);}
    for(int i=0;i<workers;++i)task_join(ids[i]);
    return b;
}
static Arr parallel_map(int64_t(*f)(int64_t),Arr a,int workers){return parallel_map_common(f,NULL,a,NULL,workers);}
static Arr parallel_map2(int64_t(*f)(int64_t,int64_t),Arr a,Arr other,int workers){return parallel_map_common(NULL,f,a,other,workers);}
'''


PARALLEL={'c':C_PARALLEL,'cpp':C_PARALLEL,'python':'''\ndef parallel_map(f,a,workers):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(f,a))
''','csharp':'''    private static List<long> parallel_map(Func<long, long> f, List<long> values, int workers) {
        long[] result = new long[values.Count];
        var options = new System.Threading.Tasks.ParallelOptions { MaxDegreeOfParallelism = workers };
        System.Threading.Tasks.Parallel.For(0, values.Count, options, i => { result[i] = f(values[i]); });
        return new List<long>(result);
    }
''','java':'''    static java.util.ArrayList<Long> parallel_map(java.util.function.LongUnaryOperator f,java.util.ArrayList<Long> a,int workers) {
        int n=a.size();long[] b=new long[n];if(n==0)return make_list();workers=Math.min(workers,n);
        java.util.concurrent.ExecutorService pool=java.util.concurrent.Executors.newFixedThreadPool(workers);
        java.util.ArrayList<java.util.concurrent.Future<?>> jobs=new java.util.ArrayList<>();
        int q=n/workers,r=n%workers,lo=0;
        try {for(int i=0;i<workers;i++){final int start=lo;lo+=q+(i<r?1:0);final int end=lo;jobs.add(pool.submit(()->{for(int j=start;j<end;j++)b[j]=f.applyAsLong(a.get(j));}));}
             for(java.util.concurrent.Future<?> job:jobs)job.get();}
        catch(InterruptedException e){Thread.currentThread().interrupt();throw new RuntimeException(e);}
        catch(java.util.concurrent.ExecutionException e){throw new RuntimeException(e.getCause());}
        finally {pool.shutdownNow();}
        return make_list(b);
    }
''','rust':'''fn parallel_map(f:fn(i64)->i64,a:Arr,workers:usize)->Arr {
    let vals=a.borrow().clone(); let n=vals.len(); if n==0 {return Rc::new(RefCell::new(Vec::new()));}
    let workers=workers.min(n);let q=n/workers;let r=n%workers;let mut lo=0;let mut jobs=Vec::new();
    for i in 0..workers {let hi=lo+q+(if i<r {1} else {0});let chunk=vals[lo..hi].to_vec();lo=hi;jobs.push(std::thread::spawn(move || chunk.into_iter().map(f).collect::<Vec<i64>>()));}
    let mut result=Vec::with_capacity(n);for job in jobs {result.extend(job.join().expect("worker failed"));}Rc::new(RefCell::new(result))
}
'''}

# Ordered zip-map: use the shortest input, matching Executor.map. Callbacks
# still pass the existing transitive scalar effect check before code emission.
PARALLEL['python'] += "\ndef parallel_map2(f,a,b,workers):\n    from concurrent.futures import ThreadPoolExecutor\n    with ThreadPoolExecutor(max_workers=workers) as pool:\n        return list(pool.map(f,a,b))\n"
PARALLEL['java'] += PARALLEL['java'].replace('parallel_map(', 'parallel_map2(').replace('LongUnaryOperator','LongBinaryOperator').replace('a,int workers','a,java.util.ArrayList<Long> other,int workers').replace('int n=a.size();','int n=Math.min(a.size(),other.size());').replace('f.applyAsLong(a.get(j))','f.applyAsLong(a.get(j),other.get(j))')
PARALLEL['csharp'] += PARALLEL['csharp'].replace('parallel_map(', 'parallel_map2(').replace('Func<long, long>','Func<long, long, long>').replace('values, int workers','values, List<long> other, int workers').replace('long[] result = new long[values.Count];','int n = Math.Min(values.Count,other.Count); long[] result = new long[n];').replace('0, values.Count, options','0, n, options').replace('f(values[i])','f(values[i],other[i])')
PARALLEL['rust'] += """
fn parallel_map2(f:fn(i64,i64)->i64,a:Arr,b:Arr,workers:usize)->Arr {
    let vals=a.borrow().clone();let other=b.borrow().clone();let n=vals.len().min(other.len());
    if n==0{return Rc::new(RefCell::new(Vec::new()));}
    let workers=workers.min(n);let q=n/workers;let r=n%workers;let mut lo=0;let mut jobs=Vec::new();
    for i in 0..workers {let hi=lo+q+(if i<r {1} else {0});let left=vals[lo..hi].to_vec();let right=other[lo..hi].to_vec();lo=hi;jobs.push(std::thread::spawn(move || left.into_iter().zip(right).map(|(x,y)|f(x,y)).collect::<Vec<i64>>()));}
    let mut result=Vec::with_capacity(n);for job in jobs{result.extend(job.join().expect("worker failed"));}Rc::new(RefCell::new(result))
}
"""
