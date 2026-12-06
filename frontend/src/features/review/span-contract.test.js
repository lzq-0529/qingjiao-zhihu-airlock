import test from 'node:test';
import assert from 'node:assert/strict';
import {redactBySpans, pointToUnit, unitToPoint, mergeReviewItems, replacementLayoutKey} from './span-contract.js';
test('emoji before a Chinese entity does not shift or truncate redaction',()=>{
 const text='😀联系人张三，结束';
 assert.equal(redactBySpans(text,[{start:4,end:6,original_text:'张三',redacted_text:'【人名1】'}]),'😀联系人【人名1】，结束');
 assert.equal(pointToUnit(text,4),5); assert.equal(unitToPoint(text,5),4);
});
test('stale, blank and overlapping edits fail instead of corrupting the draft',()=>{
 const good={start:0,end:2,original_text:'张三',redacted_text:'【人名1】'};
 assert.throws(()=>redactBySpans('张三',[{...good,redacted_text:''}]));
 assert.throws(()=>redactBySpans('李四',[good]));
 assert.throws(()=>redactBySpans('张三',[good,good]));
});
test('confirmed and excluded occurrences survive another recognition',()=>{
 const first={id:'a',start:0,end:2,original_text:'张三',redacted_text:'甲',confirmed:true};
 const second={id:'b',start:3,end:5,original_text:'李四',redacted_text:'乙'};
 const result=mergeReviewItems('张三和李四',[{...first,confirmed:false,redacted_text:'错误'},second],{items:[first],exclusions:[second]});
 assert.deepEqual(result.items,[first]);assert.equal(result.exclusions.length,1);
});
test('confirmation metadata does not invalidate rendered Office previews',()=>{
 const item={id:'a',start:0,end:2,original_text:'张三',redacted_text:'【人名1】',confirmed:false};
 assert.equal(replacementLayoutKey([item]),replacementLayoutKey([{...item,confirmed:true,confidence:1}]));
 assert.notEqual(replacementLayoutKey([item]),replacementLayoutKey([{...item,redacted_text:'【人名2】'}]));
});
