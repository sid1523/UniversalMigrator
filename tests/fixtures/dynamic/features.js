'use strict';
const {inspect}=require('util');
class A { #x=1; static n=5; constructor(a){this.a=a;} get x(){return this.#x;} set x(v){this.#x=v;} m(...r){return [this.a,...r];} static s(){return A.n;} toString(){return `A(${this.a})`;} }
class B extends A { constructor(){super(7);this.b=[1,2,{c:3}];} m(...r){return super.m(9,...r).concat(['b']);} }
class MyErr extends Error { constructor(m){super(m);this.name='MyErr';this.code=5;} }
const b=new B(); console.log(b, `${b}`, b.m(1,2), A.s(), b.x); b.x=4; console.log(b.x, b instanceof A);
try { throw new MyErr('boom'); } catch(e){ console.log(e instanceof MyErr, e instanceof Error, e.message, e.name, String(e)); } finally { console.log('fin'); }
function* g(){ let i=0; try { while(i<3) yield i++; } finally { console.log('gen done'); } return 9; }
console.log([...g()], Array.from({length:3},(_, i)=>i*i));
const {a, ...rest}={a:1,b:2,c:3}; console.log(a,rest,{...rest,d:4});
console.log([3,1,2].sort(), [10,9,1].sort((x,y)=>x-y), 'a-b-c'.split('-').map(s=>s.toUpperCase()).join('+'));
const m=new Map([['k',1],[{z:1},2]]); m.set(NaN,3); console.log(m, m.get(NaN), new Set([1,1,2]), m.size);
console.log('2024-01-05'.match(/(\d+)-(?<mo>\d+)-(\d+)/).groups.mo, 'aBc'.replace(/b/i,x=>`[${x}]`), 'x1y22'.replace(/\d+/g,'<$&>'), /^(?:a|ab)(c|bcd)(d*)$/.exec('abcd'));
console.log(0.1+0.2, 1e21, 1/3, -0, 5e-324, 123456789012345680000, (1234.5678).toFixed(2), (0.000001234).toString(), (255).toString(16), 1.005.toFixed(2), (25).toString(2), 0.5.toString(2), 1e-7, 1.7976931348623157e308);
console.log(JSON.stringify({a:[1,{b:2}],s:'q"\n',u:undefined,d:new Date(0)}), JSON.stringify([1,{a:2}],null,2), JSON.parse('{"x":[1,2,{"y":null}]}'));
label: for (let i=0;i<3;i++){ for(let j=0;j<3;j++){ if(j==1) continue label; if(i==2) break label; console.log(i,j);} }
const fs=[]; for(let i=0;i<3;i++) fs.push(()=>i); console.log(fs.map(f=>f()));
switch(3){ case 1: console.log('one'); case 3: console.log('three'); case 4: console.log('four'); break; default: console.log('no'); }
(async()=>{ console.log('async start'); await null; console.log('after await'); const r=await Promise.all([1,Promise.resolve(2),new Promise(r=>setTimeout(()=>r(3),5))]); console.log(r); for await (const x of (async function*(){yield 1; yield 2;})()) console.log('fa',x); try { await Promise.reject(new Error('rej')); } catch(e){ console.log(e.message);} })();
Promise.resolve().then(()=>console.log('micro')); setTimeout(()=>console.log('timeout'),0); console.log('sync end');
var o={get v(){return this._v*2;}, set v(x){this._v=x;}, ['comp'+1]:1}; o.v=4; console.log(o.v,o); console.log(typeof undefinedVar, typeof null, typeof (()=>1), void 0);
console.log([1,[2,[3,[4]]]].flat(Infinity), [,1,,2], new Array(3), [undefined,null], {a:{b:{c:{d:1}}}});
function f(a,b=2,...c){ return [a,b,c,arguments.length,f.length,f.name]; } console.log(f(1), f(1,undefined,3,4)); console.log(parseInt('12px'), parseFloat('3.14abc'), Number(''), Number('0x1f'), +[], +{}, [] + {}, [1,2]+'', null+1, '5'*'2', 7%-3, -7%3, 2**10, 1<<31, 1>>>0, -1>>>0, ~5);
console.log(new Date(Date.UTC(2020,1,29,12,30,15,7)).toISOString(), new Date('2020-02-30T00:00:00Z').getTime()); console.log(Symbol('q'), Symbol.iterator, [Symbol('z')], {[Symbol('k')]:1}); console.log(10n**20n, typeof 5n, 7n/2n, 5n>4, BigInt(10)+1n);
const p=new Proxy({}, {get:(t,k)=>typeof k==='string'?'prop:'+k:undefined, has:()=>true}); console.log(p.foo, 'z' in p); console.log(encodeURIComponent('é/ü ☃😀'), decodeURIComponent('%E2%98%83'), [...'a😀b'].length, '😀'.codePointAt(0), 'ß'.toUpperCase());
console.log('%s is %d years and %j', 'Bob', 42, {a:1}, 'extra'); console.log([1.5,2.25,'x'.repeat(30),'y'.repeat(30),'z'.repeat(30)], Array.from({length:30},(_, i)=>i)); console.log(b.constructor.name, Object.getOwnPropertyNames(A.prototype), Object.entries({x:1,y:2}));
try { null.foo } catch(e){ console.log(e.message) } try { undefinedFn() } catch(e){ console.log(e.name, e.message) } try { ({}).x.y } catch(e){ console.log(e.message) }
