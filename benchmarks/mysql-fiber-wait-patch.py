"""Patch a disposable, pinned core checkout. No production/default changes."""
import pathlib
import sys

root = pathlib.Path(sys.argv[1])

def replace(name, before, after):
    file = root / name
    s = file.read_text()
    if s.count(before) != 1:
        raise RuntimeError(f"{name}: expected a unique anchor")
    file.write_text(s.replace(before, after, 1))

replace("src/mysql_direct.rs",
        '    pub(super) fn close(mut self,rt:',
        '''    // CI proof only: probe readiness; do not consume bytes or move the lease.
    pub(super) fn wait_probe(&self)->bool{
        let Some(reader)=self.poll_reader.as_ref() else{return false};
        let Some(back)=self.back.as_ref() else{return false};
        if self.poisoned || self.phase==Phase::Idle || self.phase==Phase::Quit
            || self.offset<self.reply.0.len() || !reader.empty() || !back.io.buffer().is_empty()
            || self.deadline.is_none_or(|d|Instant::now()>=d){return false}
        let mut p=libc::pollfd{fd:back.io.get_ref().as_raw_fd(),events:libc::POLLIN,revents:0};
        // Calling thread exclusively owns the descriptor; zero timeout.
        unsafe{libc::poll(&mut p,1,0)==0}
    }
    pub(super) fn close(mut self,rt:''')
replace("src/mysql_wire.rs",
        '#[no_mangle]\npub unsafe extern "C" fn pr_mysql_native_read(',
        '''#[no_mangle]
pub unsafe extern "C" fn pr_mysql_native_wait_probe(handle:*mut std::ffi::c_void)->i32{
    if handle.is_null(){return 0}
    let s=unsafe{&*handle.cast::<NativeStream>()};
    if s.failed{return 0}
    match &s.io {NativeIo::Physical(lease)=>i32::from(lease.wait_probe()),NativeIo::Duplex(_)=>0}
}
#[no_mangle]
pub unsafe extern "C" fn pr_mysql_native_wait_cancel(handle:*mut std::ffi::c_void){
    if !handle.is_null(){unsafe{&mut *handle.cast::<NativeStream>()}.failed=true;}
}
#[no_mangle]
pub unsafe extern "C" fn pr_mysql_native_read(''')
replace("native/mysqlnd_bridge.c",
        'static ssize_t native_read(php_stream *s,char *p,size_t n) {',
        '''#include "Zend/zend_fibers.h"
#include "Zend/zend_interfaces.h"
#include <stdlib.h>

extern int pr_mysql_native_wait_probe(void *);
extern void pr_mysql_native_wait_cancel(void *);

static _Thread_local int mysql_wait_allowed;
void pr_mysql_wait_scope(int allowed){mysql_wait_allowed=allowed;}

static ssize_t native_read(php_stream *s,char *p,size_t n) {
    const char *ci=getenv("GITHUB_ACTIONS"), *probe=getenv("SAKER_FIXTURE_MYSQL_WAIT_PROBE");
    // Only a disposable Fixed32 gate enables this; scheduler keeps TSRM/lease on the owner.
    if(n && mysql_wait_allowed && !EG(exception) && ci && !strcmp(ci,"true") && probe && !strcmp(probe,"1")
        && EG(active_fiber) && !zend_fiber_switch_blocked()){
        while(pr_mysql_native_wait_probe(s->abstract)){
            zval delay, resumed;
            ZVAL_LONG(&delay,2);
            ZVAL_UNDEF(&resumed);
            zend_call_method_with_1_params(NULL,zend_ce_fiber,NULL,"suspend",&resumed,&delay);
            const bool ok=Z_TYPE(resumed)==IS_TRUE && !EG(exception);
            if(!Z_ISUNDEF(resumed)) zval_ptr_dtor(&resumed);
            if(!ok){
                pr_mysql_native_wait_cancel(s->abstract);
                s->eof=1;
                return -1;
            }
        }
    }''')
replace("experiments/isekai-tsrm/sync-mysql-fixture.php",
        "        if($action==='hold'){",
        """        if($action==='sql-wait'){
            file_put_contents(dirname(__DIR__,2).'/signals/'.$token.'.query',(string)$id);
            $row=$p->query('SELECT SLEEP(0.800), CONNECTION_ID()')->fetch(PDO::FETCH_NUM);
            isekai_mysql_check((int)$row[0]===0&&(int)$row[1]===$id,'query failed or lease changed during wait');
        }
        if($action==='hold'){""")
replace("experiments/isekai-tsrm/sync-mysql-client.py",
        "            assert call('bad')=={'rejected':True}",
        """            assert call('bad')=={'rejected':True}
            wait_probe=os.environ.get('SAKER_FIXTURE_MYSQL_WAIT_PROBE')
            if wait_probe is not None:
                assert owners==1 and wait_probe in ('0','1')
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    slow=ex.submit(call,'sql-wait',801)
                    wait_for(lambda:marker(801,'query').exists(),1.0)
                    slow_id=int(marker(801,'query').read_text())
                    start=time.monotonic()
                    fast=call('clean',802)
                    elapsed=time.monotonic()-start
                    fast_first=not slow.done()
                    assert slow.result()['pid']==slow_id
                    if wait_probe=='1':
                        assert fast_first and fast['pid']!=slow_id and elapsed<0.65,(fast,slow_id,elapsed)
                    else:
                        assert not fast_first and elapsed>=0.60 and fast['pid']==slow_id,(fast,slow_id,elapsed)
                    print(f'ISEKAI_MYSQL_WIRE_FIBER_PROOF enabled={wait_probe} fast_first={fast_first} fast_ms={elapsed*1000:.1f}',flush=True)
""")

# PDO in a finally/destructor may perform MySQL IO while a cancelled Fiber
# unwinds. Do not yield during that unwind (nor outside the active dispatch).
replace("native/bridge.c",
        "static int pr_fixed32_warm_step(pr_fixed32_slot *s,int start,int cancel){",
        "extern void pr_mysql_wait_scope(int allowed);\\nstatic int pr_fixed32_warm_step(pr_fixed32_slot *s,int start,int cancel){")
replace("native/bridge.c",
        'F32_CHECK(!zend_fiber_switch_blocked()&&!EG(current_execute_data),"warm owner fiber boundary");',
        'F32_CHECK(!zend_fiber_switch_blocked()&&!EG(current_execute_data),"warm owner fiber boundary");\\n    pr_mysql_wait_scope(!cancel);')
replace("native/bridge.c",
        '} zend_catch { F32_CHECK(0,"warm dispatch bailout"); } zend_end_try();',
        '} zend_catch { F32_CHECK(0,"warm dispatch bailout"); } zend_end_try();\\n    pr_mysql_wait_scope(0);')
