#!/usr/bin/env python3
"""Compare exact LVB update blocks under adversarial events and rejected mutants."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


FIELDS = {
    'clk_i': '1', 'reset_i': '1', 'flush_i': '1', 'recover_i': '1',
    'load_address_i': '32', 'response_fire': '1', 'inflight_write': '1',
    'inflight_discard': '1', 'inflight_match': '1', 'cache_response_error_i': '1',
    'response_slot': '2', 'pending_width_flat': '4*`RV32_MEMORY_WIDTH',
    'inflight_address': '32', 'cache_response_read_data_i': '32',
    'store_address_valid_i': '1', 'store_address_ready_o': '1', 'store_address_i': '32',
    'request_fire': '1', 'cache_request_write_o': '1', 'cache_request_address_o': '32',
    'commit_fire_i': 'BE_WIDTH', 'commit_lsq_valid_i': 'BE_WIDTH',
    'commit_lsq_tag_i': 'BE_WIDTH*LSQ_TAG_WIDTH', 'commit_op_i': 'BE_WIDTH*`RV32_OP_WIDTH',
    'commit_rob_tag_i': 'BE_WIDTH*ROB_TAG_WIDTH', 'busy_flat': 'LSQ_ENTRIES',
    'is_store_flat': 'LSQ_ENTRIES', 'fault_valid_flat': 'LSQ_ENTRIES',
    'generation_flat': 'LSQ_ENTRIES*2', 'address_flat': 'LSQ_ENTRIES*32',
    'width_flat': 'LSQ_ENTRIES*`RV32_MEMORY_WIDTH', 'store_data_flat': 'LSQ_ENTRIES*32',
    'rob_tag_flat': 'LSQ_ENTRIES*ROB_TAG_WIDTH',
}
ARRAYS = {'busy': ('1', 'LSQ_ENTRIES'), 'is_store': ('1', 'LSQ_ENTRIES'),
          'fault_valid': ('1', 'LSQ_ENTRIES'), 'generation': ('2', 'LSQ_ENTRIES'),
          'address': ('32', 'LSQ_ENTRIES'), 'width': ('`RV32_MEMORY_WIDTH', 'LSQ_ENTRIES'),
          'store_data': ('32', 'LSQ_ENTRIES'), 'rob_tag': ('ROB_TAG_WIDTH', 'LSQ_ENTRIES'),
          'pending_width': ('`RV32_MEMORY_WIDTH', '4')}
PARAMS = '''parameter BE_WIDTH=4, parameter LSQ_ENTRIES=8,
    parameter LSQ_INDEX_WIDTH=3, parameter LSQ_TAG_WIDTH=LSQ_INDEX_WIDTH+2,
    parameter ROB_TAG_WIDTH=7, parameter LOAD_VALUE_ENTRIES=64,
    parameter MEMORY_BYTES=268435456'''


def block(source):
    start = source.index('    localparam LOAD_VALUE_STORAGE =')
    end = source.index('    wire incoming_load_request', start)
    value = source[start:end]
    lo = value.index('    wire lv_hit =')
    hi = value.index('    integer lv_reset', lo)
    return value[:lo]+value[hi:]


def wrapper(source, name, update):
    functions = '\n'.join(re.search(r'    function(?: integer)? '+n+r';.*?    endfunction',
                                    source, re.S).group(0)
                          for n in ('index_width_for_count', 'is_mmio_store', 'is_store_op'))
    ports = ',\n'.join('    input wire ['+width+'-1:0] '+name for name, width in FIELDS.items())
    declarations = '\n'.join('    wire ['+width+'-1:0] '+name+' [0:'+size+'-1];'
                             for name, (width, size) in ARRAYS.items())
    unpack = '\n'.join('    for (n=0; n<'+size+'; n=n+1) begin: unpack_'+name+'\n'
                       '        assign '+name+'[n] = '+name+'_flat[n*'+width+' +: '+width+'];\n    end'
                       for name, (width, size) in ARRAYS.items())
    return '`include "rv32im_defs.vh"\nmodule '+name+' #(\n'+PARAMS+'\n)(\n'+ports+'\n);\n'+functions+'\n'+declarations+'\n    genvar n;\n    generate\n'+unpack+'\n    endgenerate\n'+update+'\nendmodule\n'


def bench():
    declarations = '\n'.join('    reg ['+width+'-1:0] '+name+';' for name, width in FIELDS.items())
    connections = ', '.join('.'+name+'('+name+')' for name in FIELDS)
    parameters = ', '.join('.'+n+'('+n+')' for n in
                          ('BE_WIDTH', 'LSQ_ENTRIES', 'LSQ_INDEX_WIDTH', 'LSQ_TAG_WIDTH',
                           'ROB_TAG_WIDTH', 'LOAD_VALUE_ENTRIES', 'MEMORY_BYTES'))
    instances = '\n'.join('    '+module+' #('+parameters+') '+instance+' ('+connections+');'
                          for module, instance in (('lvb_ref', 'ref'), ('lvb_candidate', 'dut')))
    clears = '\n'.join('            '+name+' = 0;' for name in FIELDS if name != 'clk_i')
    return '''`timescale 1ns/1ps
`include "rv32im_defs.vh"
module lvb_fill_equivalence_tb #('''+PARAMS+''');
'''+declarations+'\n'+instances+'''
    localparam STORAGE = LOAD_VALUE_ENTRIES > 0 ? LOAD_VALUE_ENTRIES : 1;
    localparam INDEX_WIDTH = STORAGE > 1 ? $clog2(STORAGE) : 1;
    integer event_mask, relation, commit_kind, fault_kind, step, entry, checks;
    integer same_store, same_request, same_both, alias_count, payload_differences;
    reg [31:0] random_state;
    reg [31:0] base_address, alias_address, unrelated_address, commit_address;
    reg fill_event, store_event, request_event;

    task clear_events;
        begin
'''+clears+'''
            inflight_match = 1;
            busy_flat = 1;
            is_store_flat = 1;
            generation_flat[1:0] = 2'b01;
            rob_tag_flat[0 +: ROB_TAG_WIDTH] = 9;
            commit_lsq_tag_i[0 +: LSQ_TAG_WIDTH] = (1 << LSQ_INDEX_WIDTH);
            commit_rob_tag_i[0 +: ROB_TAG_WIDTH] = 9;
            commit_lsq_valid_i = 1;
            pending_width_flat = {4{`RV32_MEMORY_WORD}};
            width_flat[0 +: `RV32_MEMORY_WIDTH] = `RV32_MEMORY_WORD;
            commit_op_i[0 +: `RV32_OP_WIDTH] = `RV32_OP_SW;
        end
    endtask

    task compare_state;
        begin
            for (entry=0; entry<STORAGE; entry=entry+1) begin
                checks = checks+1;
                if (ref.lv_valid[entry] !== dut.lv_valid[entry] ||
                        (ref.lv_valid[entry] &&
                         ({ref.lv_tag[entry],ref.lv_data[entry]} !==
                          {dut.lv_tag[entry],dut.lv_data[entry]}))) begin
                    $display("FAIL LVB equivalence entry=%0d mask=%0d relation=%0d commit=%0d fault=%0d step=%0d",
                             entry,event_mask,relation,commit_kind,fault_kind,step);
                    $finish(1);
                end
                if (!ref.lv_valid[entry] &&
                    {ref.lv_tag[entry],ref.lv_data[entry]} !== {dut.lv_tag[entry],dut.lv_data[entry]})
                    payload_differences=payload_differences+1;
            end
            if (ref.lv_lookup_tree[0] !== dut.lv_lookup_tree[0]) begin
                $display("FAIL LVB readout equivalence"); $finish(1);
            end
        end
    endtask

    task tick;
        begin
            #2; compare_state(); clk_i=1; #1; compare_state(); clk_i=0; #1;
        end
    endtask

    task select_case;
        begin
            clear_events();
            base_address = 32'h100 + ((step & 3) << 2);
            alias_address = base_address ^ (1 << 2) ^ (1 << (2+INDEX_WIDTH));
            unrelated_address = base_address ^ 32'h10;
            inflight_address = base_address;
            cache_response_read_data_i = 32'h13579bdf ^ random_state;
            fill_event = event_mask[0]; store_event = event_mask[1]; request_event=event_mask[2];
            response_fire=fill_event;
            store_address_valid_i=store_event; store_address_ready_o=1;
            request_fire=request_event; cache_request_write_o=1;
            case (relation)
                0: begin store_address_i=base_address; cache_request_address_o=base_address; end
                1: begin store_address_i=base_address; cache_request_address_o=alias_address; end
                2: begin store_address_i=alias_address; cache_request_address_o=base_address; end
                3: begin store_address_i=alias_address; cache_request_address_o=alias_address; end
                4: begin store_address_i=unrelated_address; cache_request_address_o=base_address; end
                default: begin store_address_i=base_address; cache_request_address_o=unrelated_address; end
            endcase
            commit_address = (step % 3 == 0) ? base_address :
                             ((step % 3 == 1) ? alias_address : unrelated_address);
            address_flat[0 +: 32]=commit_address;
            store_data_flat[0 +: 32]=32'habcdef00 ^ random_state;
            if (commit_kind != 0) commit_fire_i=1;
            if (commit_kind == 2) begin
                width_flat[0 +: `RV32_MEMORY_WIDTH]=`RV32_MEMORY_BYTE;
                commit_op_i[0 +: `RV32_OP_WIDTH]=`RV32_OP_SB;
            end
            if (commit_kind == 3) fault_valid_flat=1;
            if (commit_kind == 4) address_flat[0 +: 32]=32'h80000000;
            case (fault_kind)
                1: cache_response_error_i=1;
                2: recover_i=1;
                3: flush_i=1;
                4: reset_i=1;
                5: inflight_discard=1;
                6: inflight_match=0;
                7: pending_width_flat={4{`RV32_MEMORY_BYTE}};
                8: inflight_write=1;
            endcase
            load_address_i = (step[0]) ? base_address : alias_address;
            if (fill_event && store_event && store_address_i[31:2]==base_address[31:2]) same_store=same_store+1;
            if (fill_event && request_event && cache_request_address_o[31:2]==base_address[31:2]) same_request=same_request+1;
            if (fill_event && store_event && request_event && commit_fire_i[0]) same_both=same_both+1;
            if (relation==3) alias_count=alias_count+1;
        end
    endtask

    initial begin
        clk_i=0; checks=0; step=0; event_mask=0; relation=0; commit_kind=0; fault_kind=0;
        same_store=0; same_request=0; same_both=0; alias_count=0; payload_differences=0;
        random_state=32'h42c0ffee;
        clear_events(); reset_i=1; #2; clk_i=1; #1; clk_i=0; #1;
        for (event_mask=0; event_mask<8; event_mask=event_mask+1)
            for (relation=0; relation<6; relation=relation+1)
                for (commit_kind=0; commit_kind<5; commit_kind=commit_kind+1)
                    for (fault_kind=0; fault_kind<9; fault_kind=fault_kind+1) begin
                        random_state=(random_state<<1)^{32{random_state[31]}}&32'h04c11db7;
                        select_case(); tick(); step=step+1;
                    end
        if (same_store==0 || same_request==0 || same_both==0 || alias_count==0 ||
                (LOAD_VALUE_ENTRIES!=0 && payload_differences==0)) begin
            $display("FAIL LVB coverage"); $finish(1);
        end
        $display("PASS LVB equivalence cycles=%0d checks=%0d same_store=%0d same_request=%0d all_events=%0d alias=%0d hidden_payload_differences=%0d",
                 step,checks,same_store,same_request,same_both,alias_count,payload_differences);
        $finish;
    end
endmodule
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',type=Path,required=True)
    parser.add_argument('--source-root',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args(); root=args.source_root.resolve()
    candidate=root/'rtl/rv32_load_store_queue.v'; reference=args.reference.resolve()
    out=root/'build'/('lvb-fill-equivalence-'+str(time.time_ns()));out.mkdir(parents=True)
    original=reference.read_text(); changed=candidate.read_text()
    old_block=block(original); new_block=block(changed)
    (out/'reference.v').write_text(wrapper(original,'lvb_ref',old_block))
    (out/'candidate.v').write_text(wrapper(changed,'lvb_candidate',new_block))
    (out/'bench.v').write_text(bench())
    result={'completed':False,'passed':False,'source_sha256':{str(p):digest(p) for p in (reference,candidate,Path(__file__))},'tests':[]}
    def run(label,be,entries,memory,lsq,source,negative=False):
        binary=out/label; top='lvb_fill_equivalence_tb'
        args=['iverilog','-g2005','-I',str(root/'rtl'),'-s',top,'-o',str(binary),
              '-P'+top+'.BE_WIDTH='+str(be),'-P'+top+'.LOAD_VALUE_ENTRIES='+str(entries),
              '-P'+top+'.MEMORY_BYTES='+str(memory),'-P'+top+'.LSQ_ENTRIES='+str(lsq),
              '-P'+top+'.LSQ_INDEX_WIDTH='+str((lsq-1).bit_length()),
              str(out/'reference.v'),str(source),str(out/'bench.v')]
        for phase,cmd in [('build',args),('run',['vvp','-N',str(binary)])]:
            command=['timeout','-k','2','30',*cmd]
            (out/(label+'-'+phase+'.command.json')).write_text(json.dumps(command,indent=2)+'\n')
            p=subprocess.run(command,cwd=root,capture_output=True,text=True)
            log=out/(label+'-'+phase+'.log');log.write_text(p.stdout+p.stderr)
            if phase=='run' and negative:
                assert 'FAIL LVB' in p.stdout and 'PASS LVB' not in p.stdout,log
            else:
                assert p.returncode==0 and 'FAIL' not in p.stdout,log
                if phase=='run':assert 'PASS LVB equivalence' in p.stdout,log
        result['tests'].append({'name':label,'passed':True,'negative_control':negative,'log':str(log),'log_sha256':digest(log)})
    try:
        for be,entries,memory,lsq in itertools.product((1,2,4),(0,1,4,64),(4,1024,268435456),(8,16)):
            run(f'b{be}-v{entries}-m{memory}-q{lsq}',be,entries,memory,lsq,out/'candidate.v')
        mutations={
            'missing-address-invalidation':('if (store_address_valid_i && store_address_ready_o)','if (1\'b0 && store_address_valid_i && store_address_ready_o)'),
            'missing-request-invalidation':('if (request_fire && cache_request_write_o)','if (1\'b0 && request_fire && cache_request_write_o)'),
            'partial-commit-valid':('lv_valid[lv_commit_index] <= 1\'b0;','lv_valid[lv_commit_index] <= 1\'b1;'),
            'allow-error-fill':('!cache_response_error_i && !recover_i','!recover_i'),
            'allow-recovery-fill':('!cache_response_error_i && !recover_i','!cache_response_error_i'),
            'drop-store-payload':('lv_data[lv_commit_index] <= store_data[lv_commit_slot];','lv_data[lv_commit_index] <= cache_response_read_data_i;'),
        }
        for name,(needle,replacement) in mutations.items():
            assert new_block.count(needle)==1,name
            path=out/(name+'.v');path.write_text(wrapper(changed,'lvb_candidate',new_block.replace(needle,replacement)))
            run(name,4,64,268435456,8,path,True)
        assert all(digest(Path(p))==v for p,v in result['source_sha256'].items())
        result.update(completed=True,passed=True,positive_configurations=72,cycles_per_configuration=2160)
    finally:(out/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS LVB fill equivalence: 72 positive configurations and 6 rejected mutants',out,flush=True)


if __name__=='__main__':main()
