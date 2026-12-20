/* CPU-efficient checked HTTP/1.1 load. No request replay or response cache.
 * Deadline stops issuance; all outstanding requests finish and are checked. */
#define _POSIX_C_SOURCE 200809L
#include <curl/curl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>

static pthread_barrier_t ready;
static uint64_t start,cutoff;
static const char *url,*method,*expected;
static size_t expected_len;
typedef struct {uint64_t *latency;size_t n,cap,received,mismatch_offset,observed_len; unsigned char observed[160]; int bad,mismatch;} worker;

static uint64_t now(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t))abort();
    return (uint64_t)t.tv_sec*1000000u+(uint64_t)t.tv_nsec/1000u;
}
static size_t check_body(char *buf,size_t size,size_t count,void *context){
    worker *w=context;
    if(size && count>SIZE_MAX/size)return 0;
    size_t n=size*count;
    if(w->received>expected_len || n>expected_len-w->received ||
       memcmp(buf,expected+w->received,n)) {
        w->mismatch=1; w->mismatch_offset=w->received;
        w->observed_len=n<sizeof(w->observed)?n:sizeof(w->observed);
        memcpy(w->observed,buf,w->observed_len); return 0;
    }
    w->received+=n;
    return n;
}
static void *run(void *context){
    worker *w=context;
    CURL *h=curl_easy_init();
    struct curl_slist *headers=curl_slist_append(NULL,"Accept: application/json");
    if(!h||!headers)abort();
#define OPT(k,v) do{if(curl_easy_setopt(h,k,v)!=CURLE_OK)abort();}while(0)
    OPT(CURLOPT_URL,url);
    OPT(CURLOPT_HTTP_VERSION,(long)CURL_HTTP_VERSION_1_1);
    OPT(CURLOPT_HTTPHEADER,headers);
    OPT(CURLOPT_PROXY,"");
    OPT(CURLOPT_NOSIGNAL,1L);
    OPT(CURLOPT_TIMEOUT_MS,12000L);
    OPT(CURLOPT_WRITEFUNCTION,check_body);
    OPT(CURLOPT_WRITEDATA,w);
    if(!strcmp(method,"POST")){
        OPT(CURLOPT_POST,1L);
        OPT(CURLOPT_POSTFIELDS,"");
        OPT(CURLOPT_POSTFIELDSIZE,0L);
    }
#undef OPT
    pthread_barrier_wait(&ready);
    pthread_barrier_wait(&ready);
    for(;;){
        uint64_t t=now();
        if(t>=cutoff)break;
        w->received=0;w->mismatch=0;w->observed_len=0;
        CURLcode rc=curl_easy_perform(h);
        long status=0;
        CURLcode info=curl_easy_getinfo(h,CURLINFO_RESPONSE_CODE,&status);
        if(rc!=CURLE_OK||info!=CURLE_OK||
            status!=200||w->received!=expected_len){
            flockfile(stderr);
            fprintf(stderr,"Invalid HTTP response code=%ld curl=%d (%s) bytes=%zu expected=%zu mismatch=%d offset=%zu observed_hex=",status,(int)rc,curl_easy_strerror(rc),w->received,expected_len,w->mismatch,w->mismatch_offset);
            for(size_t i=0;i<w->observed_len;i++)fprintf(stderr,"%02x",w->observed[i]);
            fputc('\n',stderr);funlockfile(stderr);
            w->bad=1;break;
        }
        if(w->n==w->cap){
            size_t next=w->cap?w->cap*2:4096;
            if(next>SIZE_MAX/sizeof(uint64_t))abort();
            void *p=realloc(w->latency,next*sizeof(uint64_t));if(!p)abort();
            w->latency=p;w->cap=next;
        }
        w->latency[w->n++]=now()-t;
    }
    curl_easy_cleanup(h);curl_slist_free_all(headers);
    if(!w->n)w->bad=1;
    return NULL;
}
static int cmp(const void *a,const void *b){
    uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;
    return (x>y)-(x<y);
}
static uint64_t cpu(const struct rusage *r){
    return (uint64_t)(r->ru_utime.tv_sec+r->ru_stime.tv_sec)*1000000u+
        r->ru_utime.tv_usec+r->ru_stime.tv_usec;
}
static int number(const char *s,int max){
    char *end;long v=strtol(s,&end,10);
    if(!*s||*end||v<1||v>max)abort();
    return (int)v;
}
int main(int argc,char **argv){
    if(argc!=7)return 2;
    int port=number(argv[1],65535),c=number(argv[2],64),seconds=number(argv[3],60);
    method=argv[4];expected=argv[6];expected_len=strlen(expected);
    if((strcmp(method,"GET")&&strcmp(method,"POST"))||argv[5][0]!='/'||strchr(argv[5],':'))return 2;
    char target[4096];int len=snprintf(target,sizeof(target),"http://127.0.0.1:%d%s",port,argv[5]);
    if(len<0||(size_t)len>=sizeof(target))return 2;
    url=target;
    if(curl_global_init(CURL_GLOBAL_DEFAULT)!=CURLE_OK||pthread_barrier_init(&ready,NULL,c+1))abort();
    worker w[64]={0};pthread_t threads[64];
    for(int i=0;i<c;i++)if(pthread_create(&threads[i],NULL,run,&w[i]))abort();
    pthread_barrier_wait(&ready);
    struct rusage before,after;
    if(getrusage(RUSAGE_SELF,&before))abort();
    start=now();cutoff=start+(uint64_t)seconds*1000000;
    pthread_barrier_wait(&ready);
    size_t n=0;int bad=0;
    for(int i=0;i<c;i++){
        if(pthread_join(threads[i],NULL))abort();
        n+=w[i].n;bad|=w[i].bad;
    }
    uint64_t elapsed=now()-start;
    if(getrusage(RUSAGE_SELF,&after))abort();
    if(bad||!n)return 1;
    uint64_t *all=malloc(n*sizeof(*all));if(!all)abort();
    size_t pos=0;for(int i=0;i<c;i++){
        memcpy(all+pos,w[i].latency,w[i].n*sizeof(*all));pos+=w[i].n;free(w[i].latency);
    }
    qsort(all,n,sizeof(*all),cmp);
    printf("BENCH_LOAD_CLIENT drained-curl-http/1.1 cpu_us=%llu\n",(unsigned long long)(cpu(&after)-cpu(&before)));
    printf("BENCH_METRIC requests=%zu checked=%zu bad=0 duration_us=%llu p50_us=%llu p95_us=%llu p99_us=%llu\n",
       n,n,(unsigned long long)elapsed,(unsigned long long)all[(50*n+99)/100-1],
       (unsigned long long)all[(95*n+99)/100-1],(unsigned long long)all[(99*n+99)/100-1]);
    free(all);pthread_barrier_destroy(&ready);curl_global_cleanup();return 0;
}
