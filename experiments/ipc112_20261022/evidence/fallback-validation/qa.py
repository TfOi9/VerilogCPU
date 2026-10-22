#!/usr/bin/env python3
import argparse,itertools,json,re
from pathlib import Path
from screen import BASE,ROOT,save,run,sha

def main():
    ap=argparse.ArgumentParser();ap.add_argument('name');ap.add_argument('--tb',type=Path);args=ap.parse_args()
    out=BASE/args.name;qa=out/'qa';qa.mkdir(exist_ok=True)
    tb=args.tb or BASE/'baseline/tb'
    src=[out/'rtl/rv32im_decoder.v',out/'rtl/rv32_branch_predictor.v',out/'rtl/rv32_fetch_pipeline.v']
    ram=ROOT/'third_party/cpu2026/scripts/ram/sram_fakeram.sv'
    tests=[]
    def test(label,top,params,sources,expected=None):
        binary=qa/label
        run(['iverilog','-g2012','-Wall','-I',out/'rtl','-s',top,
             *[v for k,n in params.items() for v in ('-P',f'{top}.{k}={n}')],
             '-o',binary,*sources],out,qa/(label+'-build.log'),45)
        if expected:
            import subprocess
            cmd=['timeout','-k','5','45','vvp','-N',str(binary)]
            save(qa/(label+'-run.command.json'),cmd)
            p=subprocess.run(cmd,cwd=out,capture_output=True,text=True)
            log=qa/(label+'-run.log');log.write_text(p.stdout+p.stderr)
            assert p.returncode in (0,1) and expected in log.read_text(),label
        else:
            log=qa/(label+'-run.log');run(['vvp','-N',binary],out,log,45)
            assert 'PASS' in log.read_text(),label
        tests.append(dict(name=label,passed=True,log_sha256=sha(log)))
        print('PASS',label,flush=True)
    result=dict(completed=False,passed=False,tests=tests)
    try:
        for fe,be in itertools.product((1,2,4),repeat=2):
            test(f'fetch-f{fe}-b{be}','rv32_fetch_pipeline_tb',dict(FE_WIDTH=fe,BE_WIDTH=be),src+[tb/'rv32_fetch_pipeline_tb.v'])
            log=qa/f'lint-f{fe}-b{be}.log'
            run(['verilator','--lint-only','--language','1364-2005','-Wall','--top-module','rv32_fetch_pipeline',
                 '-I'+str(out/'rtl'),f'-GFE_WIDTH={fe}',f'-GBE_WIDTH={be}',*src],out,log,45)
            tests.append(dict(name=f'lint-f{fe}-b{be}',passed=True,log_sha256=sha(log)))
        for entries,fe,sram in itertools.product((1,4,64),(1,2,4),(0,1)):
            test(f'sram-e{entries}-f{fe}-s{sram}','rv32_fetch_sram_buffer_tb',
                 dict(FE_WIDTH=fe,BE_WIDTH=4,LINE_BUFFER_ENTRIES=entries,USE_SRAM=sram),
                 [ram,*src,tb/'rv32_fetch_sram_buffer_tb.v'])
        test('icache-integration','rv32_fetch_icache_integration_tb',{},
             [ram,*src,out/'rtl/rv32_l1_instruction_cache.v',tb/'rv32_main_memory.v',tb/'rv32_fetch_icache_integration_tb.v'])
        for violation,expected in ((1,'non-prefix ready'),(2,'unaligned redirect')):
            test(f'protocol-{violation}','rv32_fetch_pipeline_protocol_tb',dict(VIOLATION=violation),
                 src+[tb/'rv32_fetch_pipeline_tb.v'],'ERROR rv32_fetch_pipeline '+expected)
        if (BASE/'rv32_fetch_bypass_tb.v').exists():
            for fe,be,sram in itertools.product((1,2,4),(1,2,4),(0,1)):
                test(f'bypass-f{fe}-b{be}-s{sram}','rv32_fetch_bypass_tb',
                     dict(FE_WIDTH=fe,BE_WIDTH=be,USE_SRAM=sram),[ram,*src,BASE/'rv32_fetch_bypass_tb.v'])
        result.update(completed=True,passed=True)
    finally:save(qa/'results.json',result)

if __name__=='__main__':main()
