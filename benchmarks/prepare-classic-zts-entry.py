#!/usr/bin/env python3
"""A/B opt-in direct file execution for the embedded ZTS Classic HTTP probe."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
def replace_one(old, new):
    global source
    if source.count(old) != 1:
        raise SystemExit(f"Unexpected probe source: {old!r}")
    source = source.replace(old, new, 1)

replace_one("static _Thread_local uint64_t disposable_boot_ns,disposable_shutdown_ns;",
            """static _Thread_local uint64_t disposable_boot_ns,disposable_shutdown_ns;
static _Thread_local const char *disposable_entry;""")
replace_one('    eval_ok("require getenv(\'TENSEI_BOOTSTRAP\');","disposable bootstrap");', '''    if(disposable_entry){
        /* Execute the same absolute, trusted fixture as a cached script. Do
         * not compile an eval wrapper or resolve the environment per request. */
        zend_file_handle file;
        zend_stream_init_filename(&file,disposable_entry);
        volatile zend_result status=FAILURE;
        zend_first_try{
            status=zend_execute_scripts(ZEND_REQUIRE,NULL,1,&file);
        }zend_catch{status=FAILURE;}zend_end_try();
        zend_destroy_file_handle(&file);
        CHECK(status==SUCCESS&&!EG(exception),"Classic direct entry execution");
    }else{
        eval_ok("require getenv('TENSEI_BOOTSTRAP');","disposable bootstrap");
    }''')
replace_one('    if(disposable){\n        // Warm compiled code', '''    if(disposable){
        if(getenv("TENSEI_CLASSIC_DIRECT_ENTRY")){
            disposable_entry=getenv("TENSEI_BOOTSTRAP");
            CHECK(disposable_entry&&disposable_entry[0]=='/',"Classic fixture must be absolute");
            fprintf(stderr,"TENSEI_CLASSIC_DIRECT_ENTRY owner=%u\\n",owner);
        }
        // Warm compiled code''')
path.write_text(source)
