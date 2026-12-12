'use strict';
/* Shared by the overview and the per-symbol explorer. Times are broker server time. */
const MONTHS={1:'ژانویه',2:'فوریه',3:'مارس',4:'آوریل',5:'مه',6:'ژوئن',7:'ژوئیه',8:'اوت',9:'سپتامبر',10:'اکتبر',11:'نوامبر',12:'دسامبر'};
const WEEKDAYS={Monday:'دوشنبه',Tuesday:'سه‌شنبه',Wednesday:'چهارشنبه',Thursday:'پنجشنبه',Friday:'جمعه',Saturday:'شنبه',Sunday:'یکشنبه'};
const NAMES={'EURUSD.st':'یورو/دلار','GBPUSD.st':'پوند/دلار','USDJPY.st':'دلار/ین','USDCHF.st':'دلار/فرانک','USDCAD.st':'دلار آمریکا/دلار کانادا','AUDUSD.st':'دلار استرالیا/دلار','NZDUSD.st':'دلار نیوزیلند/دلار','XAUUSD.st':'طلا (اونس)','WTISPOT.st':'نفت WTI','BRENTSPOT.st':'نفت برنت','DowJones.st':'شاخص داوجونز'};
const TF_LABEL={M1:'۱ دقیقه',M5:'۵ دقیقه',M15:'۱۵ دقیقه'};
const labels={PASS:'تأیید',FAIL:'رد',UNKNOWN:'نامعلوم',ACCEPTED:'پذیرفته',REJECTED:'مردود',FILTERED:'فیلترشده',MARGINAL:'تأیید مرزی',UNDEFINED:'تعریف‌نشده',NOT_CONFIGURED:'تعریف‌نشده',READY:'آماده',PENDING_LATE_POLICY:'دیررس · سیاست تعیین نشده',REJECTED_LATE:'دیررس · ردشده',REEVALUATED:'دیررس · بازارزیابی‌شده',CLOSED:'بسته‌شده',INCOMPLETE:'پوشش ناقص',COMPLETE:'کامل',UNAVAILABLE:'داده ناکافی',SELL:'فروش',BUY:'خرید',SL:'حد ضرر',BE:'سربه‌سر',TRAIL:'حد متحرک',TK:'کراس معکوس',A1:'صاف‌شدن تنکان',A2:'کاهش فاصلهٔ خطوط',A3:'عبور خلاف جهت از کیجون',A4:'تأخیر هدف اول',B1:'انتقال حد به سربه‌سر',B2:'گسترش فاصلهٔ خطوط',B3:'شرط سوم حفظ سود',B4:'ردیابی تنکان',B5:'عبور خلاف جهت پس از هدف اول',B6:'کراس معکوس پس از هدف اول',RO_CLOSE:'بستن پیش از رول‌اوور',RO_LOSS_CLOSE:'خروج زیان‌ده در رول‌اوور',MAX_HOLD:'پایان افق نگهداری',END_OF_DATA:'پایان داده',BAR_GAP:'شکاف در دادهٔ کندل‌ها',INVALID_OHLC:'قیمت نامعتبر در کندل',MISSING_SPREAD:'اسپرد ثبت نشده',NO_ENTRY_QUOTE:'قیمت ورود در دسترس نیست',first_adverse_kijun_close_since_entry:'اولین عبور خلاف کیجون از ورود',first_adverse_kijun_close_after_TP1:'اولین عبور خلاف کیجون پس از هدف اول',ALL_BTM:'کل آرشیو',CORE_4_ONLY:'چهار شرط اصلی',CORE_4_PLUS_BASE:'پایه با فیلترهای ورود',CORE_4_PLUS_M15:'پایه و تأیید پانزده‌دقیقه‌ای',BASE:'حد ضرر و هدف ثابت',BASE_RO_CLOSE:'بستن پیش از رول‌اوور',BASE_RO_BE:'سربه‌سر در رول‌اوور',CORE:'خروج ااضطراری ترکیبی',FULL:'خروج کامل (نیازمند تعریف B3)',TK_ONLY:'فقط کراس معکوس',TP1_FULL:'هدف اول',TP2_FULL:'هدف دوم',TP3_FULL:'هدف سوم',TP1_FULL_RO_BE:'هدف اول با سربه‌سر',TP2_FULL_RO_BE:'هدف دوم با سربه‌سر',TP3_FULL_RO_BE:'هدف سوم با سربه‌سر',execution_simulated:'اجرای شبیه‌سازی‌شده',chart:'فرض ورود روی خط نمودار',core_pass:'چهار شرط تأیید',core_fail:'چهار شرط رد',core_unknown:'چهار شرط نامعلوم',rejected_late:'رد به‌علت دیررس‌بودن',pending_late_policy:'سیاست دیررس تعیین نشده',ready:'آماده',reevaluated:'بازارزیابی‌شده',unknown:'نامعلوم',rollover:'فیلتر رول‌اوور',cluster:'تکرار در خوشه',cluster_coverage_incomplete:'پوشش خوشه ناقص',cluster_leader_unverified:'رهبر خوشه تأییدنشده',base_pass:'پذیرش پایه',m15_pass:'تأیید پانزده‌دقیقه‌ای',m15_marginal:'تأیید مرزی',m15_fail:'رد پانزده‌دقیقه‌ای',m15_unknown:'پانزده‌دقیقه‌ای نامعلوم',htf_undefined:'تأیید تایم‌فریم بالاتر تعریف نشده',archived:'آرشیو‌شده',unconfigured_B3:'شرط B3 تعریف نشده',missing_observed_target:'هدف مشاهده‌نشده',invalid_observed_target_order:'ترتیب نامعتبر هدف‌ها',missing_levels:'سطوح مشاهده‌نشده',no_forward_bars:'کندل بعدی موجود نیست',missing_market_or_signal_bar:'بازار یا کندل سیگنال موجود نیست',retrospective_chart:'برداشت گذشته‌نگر چارت',missing_entry_spread:'اسپرد ورود ثبت نشده',levels_crossed_at_fill:'سطوح در لحظهٔ ورود عبورشده',missing_decision_levels:'سطوح لحظهٔ تصمیم ناموجود',no_post_decision_quote:'قیمت بعد از تصمیم ناموجود',missing_observed_levels_or_direction:'سطوح یا جهت مشاهده‌نشده',invalid_stop:'حد ضرر نامعتبر',insufficient_history:'تاریخچهٔ ناکافی',invalid_tp1:'هدف اول نامعتبر',insufficient_pivot_history:'تاریخچهٔ پیوت ناکافی',incomplete_bar:'کندل ناقص',insufficient_or_incomplete_htf_history:'تاریخچهٔ ناکافی تایم‌فریم بالاتر',missing_bar:'کندل ناموجود',missing_observed_levels_or_invalid_risk:'سطوح یا ریسک نامعتبر',tester_replay:'بازپخش تستر',raw_observation:'مشاهدهٔ خام چارت',legacy_harvest:'برداشت قدیمی',pending:'در انتظار',complete:'تأییدشده',review:'نیازمند بررسی',running:'در حال اجرا',missing_initial_frame:'فریم اولیه ثبت نشده',capture_incomplete:'برداشت ناتمام',indicator_health:'سلامت اندیکاتور',tick_bounds_mismatch:'ناهمخوانی مرز تیک',tick_count_mismatch:'ناهمخوانی شمار تیک',gap_over_traded_minutes:'شکاف روی دقیقهٔ معامله‌شده',visual_launch_not_confirmed:'اجرای بصری تأیید نشد',pilot_reference_mismatch:'ناهمخوانی با مرجع'};
const cls=v=>['PASS','MARGINAL','ACCEPTED','BUY','COMPLETE','READY','REEVALUATED','CLOSED','complete','closed'].includes(v)?'pass':['FAIL','REJECTED','SELL','INCOMPLETE','review','error','interrupted'].includes(v)?'fail':'warn';
const finite=x=>typeof x==='number'&&Number.isFinite(x);
const num=(v,n=3)=>v==null||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('fa-IR',{maximumFractionDigits:n,useGrouping:false});
const pct=v=>finite(v)?num(100*v,1)+'٪':'—';
const digits=s=>String(s).replace(/\d/g,c=>'۰۱۲۳۴۵۶۷۸۹'[Number(c)]);
const clock=t=>t?digits(t.slice(11,16)):'نامعلوم';
const date=t=>t?digits(t.slice(8,10))+' '+(MONTHS[Number(t.slice(5,7))]||'')+' · '+clock(t):'نامعلوم';
const day=t=>t?digits(t.slice(8,10))+' '+(MONTHS[Number(t.slice(5,7))]||''):'';
const tr=k=>k==null?'—':labels[k]||(/^TP\d+$/.test(k)?'هدف '+digits(k.slice(2)):k);
const name=s=>NAMES[s]||s;
function elem(tag,text,cl){const el=document.createElement(tag);if(text!=null)el.textContent=text;if(cl)el.className=cl;return el;}
function term(k){return labels[k]||k==null?document.createTextNode(tr(k)):elem('bdi',String(k));}
function fact(label,value){const d=elem('div');d.append(elem('small',label),elem('strong',value));return d;}
function pill(text,kind){return elem('span',text,'pill '+cls(kind));}
function ltr(text){const td=elem('td',text,'num');return td;}
function tableRow(values){const row=elem('tr');for(const value of values)row.append(value instanceof HTMLTableCellElement?value:cellOf(value));return row;}
function cellOf(value){const cell=elem('td');if(value instanceof Node)cell.append(value);else cell.textContent=value;return cell;}
function headRow(values){const row=elem('tr');for(const value of values){const th=elem('th');th.scope='col';if(value instanceof Node)th.append(value);else th.textContent=value;row.append(th);}return row;}
function dataTable(headers,rows){const t=elem('table');t.append(headRow(headers));const body=elem('tbody');for(const r of rows)body.append(r);t.append(body);return t;}
function scroll(node){const box=elem('div',null,'scroll');box.append(node);return box;}
function factGrid(items){const grid=elem('div',null,'factGrid');for(const [label,value] of items)grid.append(fact(label,value));return grid;}
function kpis(items){return items.map(([label,value])=>{const box=elem('div',null,'kpi');box.append(elem('strong',num(value)),elem('span',label));return box;});}
function bindTheme(){$('theme').onclick=()=>{const light=document.documentElement.dataset.theme!=='light';document.documentElement.dataset.theme=light?'light':'dark';$('theme').textContent=light?'نمای تیره':'نمای روشن';};}
const $=id=>document.getElementById(id);
const ns='http://www.w3.org/2000/svg';
function svg(parent,tag,attrs,text){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!=null)n.textContent=text;parent.append(n);return n;}
function priceGraph(data,g,readout,initial=-1,onSeek=null,boundaryLabel=''){
 g.replaceChildren();g.onpointermove=null;g.onkeydown=null;const bars=data?.bars||[];if(!bars.length){readout.textContent='کندل کامل برای این بازه موجود نیست.';return;}
 const n=bars.length,left=8,right=803,top=18,bottom=274,total=n+data.future;
 const vals=bars.flatMap(b=>b.slice(1).filter(finite)).concat(Object.values(data.lines).flatMap(line=>line.map(p=>p[1])));if(!vals.length){readout.textContent='قیمت معتبر موجود نیست.';return;}
 const lo=Math.min(...vals),hi=Math.max(...vals),pad=Math.max((hi-lo)*.06,1e-5),y=v=>bottom-(v-lo+pad)/(hi-lo+2*pad)*(bottom-top),x=i=>left+(i+.5)*(right-left)/total;
 const d=line=>line.map(([i,v],j)=>`${j?'L':'M'}${x(i).toFixed(2)},${y(v).toFixed(2)}`).join(' ');
 for(let j=0;j<5;j++){const v=lo+(hi-lo)*j/4;svg(g,'line',{x1:left,x2:right,y1:y(v),y2:y(v),stroke:'var(--grid)'});svg(g,'text',{x:right+8,y:y(v)+4,'font-size':13},num(v,PRICE_DIGITS));}
 const ax=new Map(data.lines.a),bx=new Map(data.lines.b),common=[...ax.keys()].filter(i=>bx.has(i));if(common.length){const points=common.map(i=>[i,ax.get(i)]).concat(common.slice().reverse().map(i=>[i,bx.get(i)]));svg(g,'path',{d:d(points)+'Z',fill:'var(--cloud)',opacity:.16});}
 for(const [key,color] of Object.entries({a:'--cloud',b:'--cloud',tenkan:'--ten',kijun:'--kij',chikou:'--lag'}))svg(g,'path',{d:d(data.lines[key]),fill:'none',stroke:`var(${color})`,'stroke-width':key==='a'||key==='b'?1:1.7,'stroke-dasharray':key==='chikou'?'4 3':''});
 const bw=Math.max(2,(right-left)/total*.56);
 bars.forEach(([t,o,h,l,c],i)=>{if(![o,h,l,c].every(finite))return;const color=c>=o?'var(--good)':'var(--bad)';svg(g,'line',{x1:x(i),x2:x(i),y1:y(h),y2:y(l),stroke:color});svg(g,'rect',{x:x(i)-bw/2,y:Math.min(y(o),y(c)),width:bw,height:Math.max(1.2,Math.abs(y(o)-y(c))),fill:color});});
 svg(g,'line',{x1:x(n-.5),x2:x(n-.5),y1:top,y2:bottom,stroke:'var(--accent)','stroke-dasharray':'4 4'});svg(g,'text',{x:x(n+1),y:top+7,'font-size':13},'ابر پیشرو');for(const i of [0,Math.floor(n/2),n-1])svg(g,'text',{x:x(i),y:302,'font-size':13},digits(bars[i][0].slice(11)));
 const guide=svg(g,'line',{x1:0,x2:0,y1:top,y2:bottom,stroke:'var(--muted)','stroke-dasharray':'2 3'});
 if(boundaryLabel && data.boundary>=0 && data.boundary<=n){const marker=x(data.boundary-.5);svg(g,'line',{x1:marker,x2:marker,y1:top,y2:bottom,stroke:'var(--ink)','stroke-dasharray':'2 4'});svg(g,'text',{x:marker+3,y:top+18,'font-size':13},boundaryLabel);}
 let cursor;
 function seek(i){cursor=Math.max(0,Math.min(i,n-1));onSeek?.(cursor);const b=bars[cursor];guide.setAttribute('x1',x(cursor));guide.setAttribute('x2',x(cursor));readout.textContent=`${date(b[0])}  ·  باز ${num(b[1],PRICE_DIGITS)}   |   بیشینه ${num(b[2],PRICE_DIGITS)}   |   کمینه ${num(b[3],PRICE_DIGITS)}   |   بسته ${num(b[4],PRICE_DIGITS)}`;}
 seek(initial<0?n-1:initial);g.onpointermove=e=>{const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(g.getScreenCTM().inverse());seek(Math.floor((pt.x-left)*total/(right-left)));};g.onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();seek(cursor+(e.key==='ArrowRight'?1:-1));}};
}
/* Candle store: t = minutes since the page origin. A bar is known only once it has closed. */
const pad2=v=>String(v).padStart(2,'0');
function minute(iso,origin){const p=s=>[+s.slice(0,4),+s.slice(5,7)-1,+s.slice(8,10),+s.slice(11,13),+s.slice(14,16)];return (Date.UTC(...p(iso))-Date.UTC(...p(origin)))/60000;}
function stamp(min,origin){const d=new Date(Date.UTC(+origin.slice(0,4),+origin.slice(5,7)-1,+origin.slice(8,10))+min*60000);return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth()+1)}-${pad2(d.getUTCDate())} ${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;}
function closedBars(store,cutoff){let lo=0,hi=store.t.length;while(lo<hi){const m=(lo+hi)>>1;if(store.t[m]+store.tf<=cutoff)lo=m+1;else hi=m;}return lo;}
function lowerBound(xs,x){let lo=0,hi=xs.length;while(lo<hi){const m=(lo+hi)>>1;if(xs[m]<x)lo=m+1;else hi=m;}return lo;}
function sliceBars(store,end,start=0){const n=end-start,t=new Array(n),o=new Array(n),h=new Array(n),l=new Array(n),c=new Array(n);for(let i=0;i<n;i++){t[i]=store.t[start+i];o[i]=store.o[start+i];h[i]=store.h[start+i];l[i]=store.l[start+i];c[i]=store.c[start+i];}return {t,o,h,l,c};}
function higherFrame(base,higher,cutoff,minutes){
 // Closed bars of the higher timeframe plus one formed only from closed base bars of the running bucket.
 const bars=sliceBars(higher,closedBars(higher,cutoff)),last=closedBars(base,cutoff);
 if(!last)return bars;
 const end=base.t[last-1],bucket=Math.floor(end/minutes)*minutes;
 if(bucket+minutes<=cutoff)return bars;               // that bucket is already a closed native bar
 const from=lowerBound(base.t,bucket);
 if(from>=last)return bars;
 let high=-Infinity,low=Infinity;for(let i=from;i<last;i++){if(base.h[i]>high)high=base.h[i];if(base.l[i]<low)low=base.l[i];}
 bars.t.push(bucket);bars.o.push(base.o[from]);bars.h.push(high);bars.l.push(low);bars.c.push(base.c[last-1]);
 return bars;
}
let ORIGIN='';   // ISO start of the study; the candle store counts minutes from it
let PRICE_DIGITS=5;   // decimals of the symbol on the page; charts label prices with them
function chartData(frame,p,count){
 // Same as the engine's chart: Ichimoku from the bars known at the cutoff, drawn by ordinal slot.
 const need=Math.max(0,frame.t.length-(count+p.displacement)-60);
 const n=frame.t.length-need,t=frame.t.slice(need),o=frame.o.slice(need),h=frame.h.slice(need),l=frame.l.slice(need),c=frame.c.slice(need);
 const mid=k=>{const out=new Array(n).fill(NaN);for(let i=k-1;i<n;i++){let hi=-Infinity,lo=Infinity;for(let j=i-k+1;j<=i;j++){if(h[j]>hi)hi=h[j];if(l[j]<lo)lo=l[j];}out[i]=(hi+lo)/2;}return out;};
 const tenkan=mid(p.tenkan),kijun=mid(p.kijun),aRaw=tenkan.map((v,i)=>(v+kijun[i])/2),bRaw=mid(p.senkou_b);
 const take=Math.min(n,count+p.displacement),start=Math.max(0,take-count),offset=n-take;
 const round=v=>Math.round(v*1e7)/1e7;
 const points=(values,shift=0)=>{const out=[];for(let i=0;i<take;i++){const x=i-start+shift,v=values[offset+i];if(x>=0&&Number.isFinite(v))out.push([x,round(v)]);}return out;};
 return {bars:Array.from({length:take},(_,i)=>[stamp(t[offset+i],ORIGIN),...[o,h,l,c].map(column=>Number.isFinite(column[offset+i])?column[offset+i]:null)]).slice(start),
         future:p.displacement,lines:{tenkan:points(tenkan),kijun:points(kijun),a:points(aRaw,p.displacement),b:points(bRaw,p.displacement),chikou:points(c,-p.displacement)}};
}
function equityChart(series,g,readout){
 // Upper band: cumulative net R in decision order. Lower band: fall from the running peak.
 g.replaceChildren();g.onpointermove=null;const pts=series||[];
 if(pts.length<2){readout.textContent='نتیجهٔ بسته‌شده‌ای برای رسم منحنی در این مجموعه موجود نیست.';return;}
 const left=62,right=870,top=22,mid=150,base=190;
 const cum=pts.map(p=>p[1]),drop=pts.map(p=>p[2]),lo=Math.min(0,...cum),hi=Math.max(0,...cum),span=(hi-lo)||1,peak=Math.max(1e-9,...drop);
 const x=i=>left+(right-left)*i/(pts.length-1),y=v=>mid-(mid-top)*(v-lo)/span,yd=v=>base-(base-mid-14)*v/peak;
 svg(g,'text',{x:left,y:12,'font-size':12},'ریسک تجمعی خالص');svg(g,'text',{x:right,y:12,'font-size':12,'text-anchor':'end'},`${day(pts[0][0])} تا ${day(pts.at(-1)[0])} · ${digits(pts.length)} نتیجه`);
 for(const v of [lo,(lo+hi)/2,hi]){svg(g,'line',{x1:left,x2:right,y1:y(v),y2:y(v),stroke:v===0?'var(--muted)':'var(--grid)','stroke-dasharray':v===0?'2 4':''});svg(g,'text',{x:left-8,y:y(v)+4,'font-size':12,'text-anchor':'end'},num(v,1));}
 svg(g,'path',{d:cum.map((v,i)=>`${i?'L':'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' '),class:'curve'});
 svg(g,'text',{x:left,y:mid+12,'font-size':12},'افت سرمایه از سقف');svg(g,'text',{x:left-8,y:base+4,'font-size':12,'text-anchor':'end'},num(peak,1));
 svg(g,'path',{d:drop.map((v,i)=>`${i?'L':'M'}${x(i).toFixed(1)},${yd(v).toFixed(1)}`).join(' '),class:'drop'});
 const guide=svg(g,'line',{x1:0,x2:0,y1:top,y2:base,stroke:'var(--muted)','stroke-dasharray':'2 3'});
 const seek=i=>{guide.setAttribute('x1',x(i));guide.setAttribute('x2',x(i));readout.textContent=`${date(pts[i][0])}  ·  ریسک تجمعی ${num(pts[i][1],2)}   |   افت از سقف ${num(pts[i][2],2)}`;};
 seek(pts.length-1);g.onpointermove=e=>{const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(g.getScreenCTM().inverse());seek(Math.max(0,Math.min(pts.length-1,Math.round((pt.x-left)*(pts.length-1)/(right-left)))));};
}
async function inflate(id){
 const bin=Uint8Array.from(atob($(id).textContent.trim()),c=>c.charCodeAt(0));
 const stream=new Blob([bin]).stream().pipeThrough(new DecompressionStream('gzip'));
 return JSON.parse(await new Response(stream).text());
}
/* Statistics of a list of signal records, for one price model and one exit policy. */
function tradesOf(list,mode,policy){const trades=[];let unresolved=0;for(const c of list){const t=c.outcome.policies[mode][policy];if(t.status==='CLOSED'&&finite(t.result_r))trades.push({c,r:t.result_r,hold:t.entry_time&&t.exit_time?(Date.parse(t.exit_time.replace(' ','T')+'Z')-Date.parse(t.entry_time.replace(' ','T')+'Z'))/60000:null,ambiguous:!!t.ambiguous});else unresolved++;}return {trades,unresolved};}
function statsOf(list,mode,policy){
 const {trades,unresolved}=tradesOf(list,mode,policy),rs=trades.map(t=>t.r),wins=rs.filter(r=>r>0),losses=rs.filter(r=>r<0),holds=trades.map(t=>t.hold).filter(finite);
 let peak=0,dd=0;const curve=[],drop=[];let total=0;for(const r of rs){total+=r;peak=Math.max(peak,total);dd=Math.max(dd,peak-total);curve.push(total);drop.push(peak-total);}
 return {signals:list.length,closed:rs.length,unresolved,winRate:rs.length?wins.length/rs.length:null,mean:rs.length?total/rs.length:null,total:rs.length?total:null,dd:rs.length?dd:null,
         profitFactor:losses.length?wins.reduce((a,b)=>a+b,0)/-losses.reduce((a,b)=>a+b,0):null,hold:holds.length?holds.reduce((a,b)=>a+b,0)/holds.length:null,ambiguous:trades.filter(t=>t.ambiguous).length,
         curve:trades.map((t,i)=>[t.c.decision.decision_time||t.c.decision.as_of,Math.round(curve[i]*1000)/1000,Math.round(drop[i]*1000)/1000])};
}
