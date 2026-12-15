#property strict
#include "BTML1Contract.mqh"

input string InpBundle="";      // Folder relative to Common/Files/btm_live
input string InpSignalId="";
input string InpTehranTime="";  // yyyy-mm-dd HH:MM[:SS[.mmm]]
input bool InpAllowSynthetic=false;

struct L1Signal
{
   string id,side,server,utc,tehran,bid,ask,a,b,status,reason;
   datetime bar,arrow,m5,reference;
   double arrow_price;
   int code;
   long seq,seen;
};
struct L1Level
{
   int signal;
   long seq,observed;
   string name;
   double price;
};
L1Signal items[];
L1Level levels[];
int selected=-1, pending=-1, attempts=0, cloud_handle=INVALID_HANDLE;
long chart_m1=0,chart_m5=0;
bool want_m5=false, observation=false;
string prefix,coverage,bundle_source,notice="",matches="";
string observation_issues[];
int issue_cursor=-1;
string run_ids[];

bool ReadChecked(const string path,const string hash,uchar &data[])
{
   return StringLen(hash)==64 && L1Read(path,data) && L1Hash(data)==hash;
}

int FindId(const string id)
{
   for(int i=0;i<ArraySize(items);i++) if(items[i].id==id) return i;
   return -1;
}

bool LoadDaily(const string base,const string expected_day,const string expected_ready,string &error)
{
   error="بسته پیدا نشد یا هنوز کامل نیست";
   uchar ready[],manifest[],payload[],other[];
   if(!L1Read(base+"ready.tsv",ready) || !L1Read(base+"manifest.tsv",manifest)) return false;
   error="ساختار یا هش بسته معتبر نیست";
   string marker=L1Text(ready),m[],f[],lines[];
   if(marker!="R\t"+L1_REVIEW+"\t"+L1Hash(manifest)+"\n") return false;
   if(expected_ready!="" && L1Hash(ready)!=expected_ready) return false;
   if(!L1Lines(L1Text(manifest),lines) || ArraySize(lines)!=1 || L1Fields(lines[0],m)!=22 ||
      m[0]!="M" || m[1]!=L1_REVIEW || !L1Token(m[2]) ||
      (expected_day!="" && m[6]!=expected_day)) return false;
   int runs=ArraySize(run_ids);
   for(int i=0;i<runs;i++) if(run_ids[i]==m[2]) return false;
   if(ArrayResize(run_ids,runs+1)!=runs+1) return false;
   run_ids[runs]=m[2];
   if(bundle_source!="" && bundle_source!=m[3]) return false;
   bundle_source=m[3];
   error="نماد یا سرور بسته با چارت طلا یکسان نیست";
   if(m[4]!=AccountInfoString(ACCOUNT_SERVER) || m[5]!=_Symbol) return false;
   error="منبع بسته برای این بازبین مجاز نیست";
   if(m[3]!="tester" && !(m[3]=="synthetic" && InpAllowSynthetic)) return false;
   error="داده‌ها یا ارجاع‌های بسته ناسازگارند";
   if(m[12]!="9" || m[13]!="26" || m[14]!="52" || m[15]!="26" ||
      !ReadChecked(base+"review.tsv",m[16],payload) || !ReadChecked(base+"capture.tsv",m[17],other) ||
      !ReadChecked(base+"signals.csv",m[18],other)) return false;
   if(m[3]=="tester" && (!ReadChecked(base+"broker_ticks.tsv",m[20],other) ||
      !ReadChecked(base+"evidence.tsv",m[21],other))) return false;
   if(m[3]=="synthetic" && m[21]!="") return false;
   if(!L1Lines(L1Text(payload),lines)) return false;
   int count=ArraySize(lines);
   if(count<2 || L1Fields(lines[0],f)!=7 || f[0]!="H" || f[1]!=L1_REVIEW) return false;
   for(int i=2;i<7;i++) if(f[i]!=m[i]) return false;
   int current=-1,quality=0,first_item=ArraySize(items),first_level=ArraySize(levels);
   long prior=0;
   for(int i=1;i<count-1;i++)
   {
      int n=L1Fields(lines[i],f);
      if(n==20 && f[0]=="S")
      {
         long seq=StringToInteger(f[2]),seen=StringToInteger(f[8]);
         if(f[1]!=m[2]+":"+(string)seq || FindId(f[1])>=0 || seq<=prior || seq>StringToInteger(m[11]) ||
            (f[3]!="BUY" && f[3]!="SELL") || seen<=0 || (current>=0 && seen<items[current].seen)) return false;
         string why;
         if(L1Verdict(f[3],StringToDouble(f[12]),StringToDouble(f[16]),StringToDouble(f[17]),why)!=f[18] || why!=f[19]) return false;
         prior=seq;
         current=ArraySize(items);
         if(ArrayResize(items,current+1)!=current+1) return false;
         items[current].id=f[1]; items[current].seq=seq; items[current].side=f[3];
         items[current].bar=(datetime)StringToInteger(f[4]); items[current].arrow=(datetime)StringToInteger(f[5]);
         items[current].arrow_price=StringToDouble(f[6]); items[current].code=(int)StringToInteger(f[7]);
         items[current].seen=seen; items[current].server=f[9]; items[current].utc=f[10]; items[current].tehran=f[11];
         items[current].bid=f[12]; items[current].ask=f[13];
         items[current].m5=(datetime)StringToInteger(f[14]); items[current].reference=(datetime)StringToInteger(f[15]);
         items[current].a=f[16]; items[current].b=f[17]; items[current].status=f[18]; items[current].reason=f[19];
      }
      else if(n==6 && f[0]=="L" && current>=0 && f[1]==items[current].id)
      {
         int k=ArraySize(levels);
         long seq=StringToInteger(f[2]),observed=StringToInteger(f[3]);
         if(!L1Token(f[4]) || (f[5]!="" && !L1PriceOK(StringToDouble(f[5]))) || seq<items[current].seq ||
            seq>StringToInteger(m[11]) || observed<items[current].seen || ArrayResize(levels,k+1)!=k+1) return false;
         levels[k].signal=current; levels[k].seq=seq; levels[k].observed=observed;
         levels[k].name=f[4]; levels[k].price=StringToDouble(f[5]);
      }
      else if(n==4 && f[0]=="Q" && StringToInteger(f[1])>0 && StringToInteger(f[1])<=StringToInteger(m[11]) && L1Token(f[3]))
      {
         int k=ArraySize(observation_issues);
         if(ArrayResize(observation_issues,k+1)!=k+1) return false;
         observation_issues[k]=f[2]+" | #"+f[1]+" | "+f[3];
         quality++;
      }
      else return false;
   }
   if(L1Fields(lines[count-1],f)!=4 || f[0]!="Z" || f[1]!=m[8] || f[2]!=m[9] || f[3]!=m[10] ||
      f[1]!=(string)(ArraySize(items)-first_item) || f[2]!=(string)(ArraySize(levels)-first_level) ||
      f[3]!=(string)quality || !L1Read(base+"ready.tsv",other) || L1Text(other)!=marker) return false;
   coverage+=(coverage=="" ? "" : " | ")+m[6]+": "+m[7]+" ("+(string)quality+")";
   return true;
}

bool LoadBundle(string &error)
{
   error="بسته پیدا نشد یا هنوز کامل نیست";
   if(!L1Token(InpBundle)) return false;
   string base=L1_ROOT+InpBundle+"\\";
   uchar ready[],payload[],check[];
   if(!L1Read(base+"ready.tsv",ready)) return false;
   string marker=L1Text(ready);
   if(StringFind(marker,"I\t")!=0) return LoadDaily(base,"","",error);
   error="فهرست روزهای بسته معتبر نیست";
   if(!L1Read(base+"index.tsv",payload) || marker!="I\t"+L1_REVIEW+"\t"+L1Hash(payload)+"\n") return false;
   string lines[],fields[];
   if(!L1Lines(L1Text(payload),lines)) return false;
   int n=ArraySize(lines);
   if(n<2 || n>6 || L1Fields(lines[0],fields)!=3 || fields[0]!="I" || fields[1]!=L1_REVIEW || fields[2]!=(string)(n-1)) return false;
   int prev=6;
   for(int i=1;i<n;i++)
   {
      if(L1Fields(lines[i],fields)!=3 || fields[0]!="D" || StringLen(fields[1])!=10 || StringLen(fields[2])!=64) return false;
      int d=(int)StringToInteger(StringSubstr(fields[1],8));
      if(d<=prev || d>11 || fields[1]!=StringFormat("2026-12-%02d",d)) return false;
      if(!LoadDaily(base+fields[1]+"\\",fields[1],fields[2],error)) return false;
      prev=d;
   }
   return L1Read(base+"ready.tsv",check) && L1Text(check)==marker;
}

void Widget(const string suffix,const ENUM_OBJECT type,const int x,const int y,const int w,const string text)
{
   string name=prefix+suffix;
   if(ObjectFind(0,name)<0) ObjectCreate(0,name,type,0,0,0);
   ObjectSetInteger(0,name,OBJPROP_XDISTANCE,x);
   ObjectSetInteger(0,name,OBJPROP_YDISTANCE,y);
   ObjectSetInteger(0,name,OBJPROP_FONTSIZE,10);
   ObjectSetString(0,name,OBJPROP_FONT,"Tahoma");
   ObjectSetInteger(0,name,OBJPROP_COLOR,type==OBJ_LABEL ? clrGainsboro : clrBlack);
   if(type!=OBJ_LABEL)
   {
      ObjectSetInteger(0,name,OBJPROP_XSIZE,w);
      ObjectSetInteger(0,name,OBJPROP_YSIZE,22);
   }
   ObjectSetString(0,name,OBJPROP_TEXT,text);
}

string Why(const string code)
{
   if(code=="ABOVE") return "بالاتر از سقف ابر";
   if(code=="BELOW") return "پایین‌تر از کف ابر";
   if(code=="EDGE") return "قیمت روی لبه است";
   if(code=="INSIDE") return "قیمت داخل ابر است";
   if(code=="WRONG_SIDE") return "قیمت در سمت نامناسب ابر است";
   return "دادهٔ ناقص: "+code;
}

string CloudComparison(const L1Signal &s)
{
   if(s.bid=="" || s.a=="" || s.b=="") return s.status+" | "+Why(s.reason);
   bool a_high=StringToDouble(s.a)>=StringToDouble(s.b);
   string top=a_high ? s.a : s.b,bottom=a_high ? s.b : s.a;
   return "Bid "+s.bid+(s.side=="BUY" ? " > "+top : " < "+bottom)+" ?  "+s.status+" | "+Why(s.reason);
}

void ChartNote(const long chart,const string suffix,const int y,const string text)
{
   string name=prefix+"overlay_note_"+suffix;
   if(!ObjectCreate(chart,name,OBJ_LABEL,0,0,0)) return;
   ObjectSetInteger(chart,name,OBJPROP_XDISTANCE,10);
   ObjectSetInteger(chart,name,OBJPROP_YDISTANCE,y);
   ObjectSetInteger(chart,name,OBJPROP_COLOR,clrGold);
   ObjectSetInteger(chart,name,OBJPROP_FONTSIZE,10);
   ObjectSetString(chart,name,OBJPROP_FONT,"Tahoma");
   ObjectSetString(chart,name,OBJPROP_TEXT,text);
}

void Panel(const bool reset_input=false)
{
   Widget("title",OBJ_LABEL,10,12,0,"بازبین طلا | BTM Level 1");
   if(reset_input || ObjectFind(0,prefix+"query")<0) Widget("query",OBJ_EDIT,10,35,375,"");
   Widget("find",OBJ_BUTTON,390,35,95,"Find ID / Tehran");
   Widget("prev",OBJ_BUTTON,10,62,80,selected>0 ? "Previous" : "—");
   Widget("next",OBJ_BUTTON,95,62,80,selected>=0 && selected+1<ArraySize(items) ? "Next" : "—");
   Widget("m5",OBJ_BUTTON,180,62,140,"Open M5 at signal");
   Widget("obs",OBJ_BUTTON,325,62,160,"M1 observation");
   Widget("quality",OBJ_BUTTON,490,62,120,ArraySize(observation_issues)>0 ? "Quality notes" : "—");
   Widget("notice",OBJ_LABEL,10,90,0,notice);
   Widget("coverage",OBJ_LABEL,10,109,0,coverage);
   Widget("matches",OBJ_LABEL,10,127,0,matches);
   if(selected<0) { ChartRedraw(); return; }
   L1Signal s=items[selected];
   Widget("id",OBJ_EDIT,10,148,475,s.id);
   ObjectSetInteger(0,prefix+"id",OBJPROP_READONLY,true);
   Widget("when",OBJ_LABEL,10,175,0,(string)(selected+1)+" / "+(string)ArraySize(items)+" | "+s.side+" | تهران "+s.tehran);
   Widget("server",OBJ_LABEL,10,194,0,"سرور "+s.server+" | UTC "+s.utc);
   Widget("quotes",OBJ_LABEL,10,213,0,"Bid "+s.bid+" | Ask "+s.ask+" | زمان دقیق از تیک آرشیو، محور M1 کندلی است");
   Widget("bars",OBJ_LABEL,10,232,0,"کندل منتسب: "+(s.bar ? TimeToString(s.bar,TIME_DATE|TIME_SECONDS) : "نامعلوم")+" | نقش: ارزیابی نشده");
   Widget("cloud",OBJ_LABEL,10,251,0,"M5 Cloud | A "+s.a+" | B "+s.b+" | "+(s.m5 ? TimeToString(s.m5,TIME_DATE|TIME_MINUTES) : "نامعلوم"));
   string bounds="";
   if(s.a!="" && s.b!="")
   {
      bool a_high=StringToDouble(s.a)>=StringToDouble(s.b);
      bounds="سقف "+(a_high?s.a:s.b)+" | کف "+(a_high?s.b:s.a)+" | ";
   }
   Widget("verdict",OBJ_LABEL,10,270,0,bounds+CloudComparison(s));
   Widget("levels",OBJ_LABEL,10,289,0,"آمادگی معامله: هدف منتخب هنوز تعیین نشده؛ خطوط دیررس برچسب جدا دارند");
   ChartRedraw();
}

void ClearOverlay(const long chart)
{
   if(chart>0) ObjectsDeleteAll(chart,prefix+"overlay_");
}

void Marker(const long chart,const string suffix,const datetime t,const double price,const int code,const color ink,const string tip)
{
   if(t<=0 || !L1PriceOK(price)) return;
   string name=prefix+"overlay_"+suffix;
   if(ObjectCreate(chart,name,OBJ_ARROW,0,t,price))
   {
      ObjectSetInteger(chart,name,OBJPROP_ARROWCODE,code);
      ObjectSetInteger(chart,name,OBJPROP_COLOR,ink);
      ObjectSetString(chart,name,OBJPROP_TOOLTIP,tip);
   }
}

void Overlay(const long chart,const int index,const bool m5)
{
   L1Signal s=items[index];
   ClearOverlay(chart);
   datetime seen=(datetime)(s.seen/1000);
   if(!m5) Marker(chart,"arrow",s.arrow,s.arrow_price,s.code,clrDodgerBlue,"فلش ثبت‌شدهٔ BTM");
   if(m5 || !s.arrow || (long)s.arrow*1000!=s.seen)
   {
      Marker(chart,"seen",seen,StringToDouble(s.bid),159,clrGold,"لحظهٔ مشاهده و تصمیم | "+s.tehran+" | "+s.id);
      if(L1PriceOK(StringToDouble(s.bid)))
      {
         string label=prefix+"overlay_observation_label";
         if(ObjectCreate(chart,label,OBJ_TEXT,0,seen,StringToDouble(s.bid)))
         {
            ObjectSetString(chart,label,OBJPROP_TEXT,"لحظهٔ مشاهده و تصمیم");
            ObjectSetInteger(chart,label,OBJPROP_COLOR,clrGold);
         }
      }
   }
   if(m5)
   {
      Marker(chart,"span_a",s.m5,StringToDouble(s.a),159,clrDeepSkyBlue,"M5 Cloud A "+s.a+" | "+s.id);
      Marker(chart,"span_b",s.m5,StringToDouble(s.b),159,clrOrange,"M5 Cloud B "+s.b+" | "+s.id);
   }
   else for(int i=0;i<ArraySize(levels);i++)
   {
      if(levels[i].signal!=index || !L1PriceOK(levels[i].price)) continue;
      datetime t=(datetime)(levels[i].observed/1000),end=t+60;
      bool later=false;
      for(int j=i+1;j<ArraySize(levels) && levels[j].signal==index;j++)
         if(levels[j].name==levels[i].name) { end=(datetime)(levels[j].observed/1000); later=true; break; }
      if(end<=t) end=t+1;
      string key=prefix+"overlay_level_"+(string)i;
      if(!ObjectCreate(chart,key,OBJ_TREND,0,t,levels[i].price,end,levels[i].price)) continue;
      ObjectSetInteger(chart,key,OBJPROP_RAY_RIGHT,!later);
      ObjectSetInteger(chart,key,OBJPROP_COLOR,levels[i].name=="SL" ? clrTomato : clrPaleGreen);
      ObjectSetInteger(chart,key,OBJPROP_STYLE,levels[i].seq>s.seq ? STYLE_DASH : STYLE_SOLID);
      string label=levels[i].name+(levels[i].seq>s.seq ? " | پس از صدور" : "");
      ObjectSetString(chart,key,OBJPROP_TOOLTIP,label+" @ "+TimeToString(t,TIME_DATE|TIME_SECONDS));
      string caption=prefix+"overlay_caption_"+(string)i;
      if(ObjectCreate(chart,caption,OBJ_TEXT,0,t,levels[i].price))
      { ObjectSetString(chart,caption,OBJPROP_TEXT,label); ObjectSetInteger(chart,caption,OBJPROP_COLOR,clrPaleGreen); }
   }
   ChartNote(chart,"id",12,s.id+" | "+s.side+" | تهران "+s.tehran);
   ChartNote(chart,"quotes",30,"Bid "+s.bid+" | Ask "+s.ask+" | سرور "+s.server);
   ChartNote(chart,"cloud",48,"M5 Cloud | A "+s.a+" | B "+s.b+" | "+CloudComparison(s));
   ChartNote(chart,"status",66,notice);
   ChartRedraw(chart);
}

void StartSelection(const int index,const bool m5=false,const bool obs=false)
{
   if(index<0 || index>=ArraySize(items)) return;
   pending=index; want_m5=m5; observation=obs; attempts=0; matches="";
   notice="در حال بررسی تاریخچهٔ دقیق";
   Panel();
}

void OnTimer()
{
   if(pending<0) return;
   L1Signal s=items[pending];
   ENUM_TIMEFRAMES tf=want_m5 ? PERIOD_M5 : PERIOD_M1;
   datetime seen=(datetime)(s.seen/1000);
   datetime t=want_m5 ? s.m5 : observation ? seen-seen%60 : s.bar;
   MqlRates probe[];
   if(t>0) CopyRates(_Symbol,tf,t,1,probe);
   if(t<=0 || !L1BarExists(_Symbol,tf,t))
   {
      if(t<=0 || ++attempts>=24) { pending=-1; notice="زمان بایگانی یا کندل دقیق موجود نیست؛ نمودار جابه‌جا نشد"; Panel(); }
      return;
   }
   long id=want_m5 ? chart_m5 : chart_m1;
   if(id==0 || ChartSymbol(id)!=_Symbol || ChartPeriod(id)!=tf)
   {
      id=ChartOpen(_Symbol,tf);
      if(id==0)
      { pending=-1; notice="باز کردن نمودار ممکن نشد"; Panel(); return; }
      if(want_m5)
      { if(cloud_handle!=INVALID_HANDLE) IndicatorRelease(cloud_handle); cloud_handle=INVALID_HANDLE; chart_m5=id; }
      else chart_m1=id;
   }
   int visible=(int)ChartGetInteger(id,CHART_WIDTH_IN_BARS);
   if(visible<=0 && ++attempts<24) return;
   int shift=iBarShift(_Symbol,tf,t,true);
   if(visible<=0 || shift<0 || !ChartSetInteger(id,CHART_AUTOSCROLL,false) ||
      !ChartNavigate(id,CHART_END,-(int)MathMax(0,shift-visible/2)))
   { pending=-1; notice="ناوبری نمودار ممکن نشد"; Panel(); return; }
   notice="";
   if(want_m5)
   {
      if(cloud_handle==INVALID_HANDLE)
      {
         cloud_handle=iIchimoku(_Symbol,PERIOD_M5,9,26,52);
         if(cloud_handle==INVALID_HANDLE || !ChartIndicatorAdd(id,0,cloud_handle))
         {
            if(cloud_handle!=INVALID_HANDLE) IndicatorRelease(cloud_handle);
            cloud_handle=INVALID_HANDLE;
         }
      }
      double a[1],b[1];
      if(cloud_handle==INVALID_HANDLE || CopyBuffer(cloud_handle,2,shift,1,a)!=1 ||
         CopyBuffer(cloud_handle,3,shift,1,b)!=1 || !L1PriceOK(a[0]) || !L1PriceOK(b[0]))
      {
         if(++attempts<24) return;
         notice="ابر بومی در دسترس نیست؛ فقط مقادیر آرشیو";
      }
      else if(s.a=="" || s.b=="") notice="تصویر ابر آرشیو ناقص است؛ حکم تغییر نمی‌کند";
      else if(MathAbs(a[0]-StringToDouble(s.a))>_Point/1000 || MathAbs(b[0]-StringToDouble(s.b))>_Point/1000)
         notice="اختلاف ابر بومی با آرشیو؛ حکم تغییر نمی‌کند";
   }
   else
   {
      selected=pending;
      ClearOverlay(chart_m5);
      if(!s.arrow) notice="مختصات فلش ثبت نشده است";
   }
   Overlay(id,pending,want_m5);
   ChartSetInteger(id,CHART_BRING_TO_TOP,true);
   pending=-1;
   Panel();
}

void Find(const string id,const string time)
{
   int by_id=id=="" ? -1 : FindId(id), found=-1,count=0;
   if(id!="" && by_id<0) { notice="شناسه در بسته نیست"; Panel(); return; }
   matches="";
   if(time!="") for(int i=0;i<ArraySize(items);i++) if(L1MatchesTime(items[i].tehran,time))
   {
      if(by_id==i || found<0) found=i;
      matches+=(count ? "; " : "")+items[i].id+" "+items[i].side+" "+items[i].tehran;
      count++;
   }
   if(time!="" && (count==0 || (by_id>=0 && by_id!=found))) notice="زمان تهران و شناسه منطبق نیستند";
   else if(time!="" && count>1 && by_id<0)
   {
      notice="چند انتشار؛ شناسهٔ دقیق را وارد کنید. فهرست کامل در Experts";
      Print("BTML1: ",matches);
   }
   else { StartSelection(by_id>=0 ? by_id : time!="" ? found : 0); return; }
   Panel();
}

int OnInit()
{
   if(MQLInfoInteger(MQL_TESTER)) return INIT_FAILED;
   prefix="BTML1R_"+(string)ChartID()+"_";
   if(!LoadBundle(notice)) { ArrayFree(items); ArrayFree(levels); ArrayFree(observation_issues); coverage=""; Panel(); return INIT_SUCCEEDED; }
   Panel(true);
   if(ArraySize(items)==0) { notice="این بسته انتشار احرازشده ندارد"; Panel(); return INIT_SUCCEEDED; }
   EventSetMillisecondTimer(250);
   Find(InpSignalId,InpTehranTime);
   return INIT_SUCCEEDED;
}

void OnChartEvent(const int event,const long &lp,const double &dp,const string &object)
{
   if(event!=CHARTEVENT_OBJECT_CLICK || StringFind(object,prefix)!=0) return;
   string action=StringSubstr(object,StringLen(prefix));
   if(action=="find")
   {
      if(ArraySize(items)==0) return;
      pending=-1;
      string q=ObjectGetString(0,prefix+"query",OBJPROP_TEXT);
      StringTrimLeft(q); StringTrimRight(q);
      if(StringLen(q)>=16 && StringSubstr(q,4,1)=="-" && StringSubstr(q,7,1)=="-" && FindId(q)<0) Find("",q);
      else Find(q,"");
   }
   else if(action=="prev" && selected>0) StartSelection(selected-1);
   else if(action=="next" && selected>=0 && selected+1<ArraySize(items)) StartSelection(selected+1);
   else if(action=="m5" && selected>=0) StartSelection(selected,true);
   else if(action=="obs" && selected>=0) StartSelection(selected,false,true);
   else if(action=="quality" && ArraySize(observation_issues)>0)
   {
      int n=ArraySize(observation_issues);
      issue_cursor=(issue_cursor+1)%n;
      matches=(string)(issue_cursor+1)+" / "+(string)n+" | "+observation_issues[issue_cursor];
      Panel();
   }
   if(action!="query" && action!="id") ObjectSetInteger(0,object,OBJPROP_STATE,false);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   if(prefix=="") return;
   ObjectsDeleteAll(0,prefix);
   ClearOverlay(chart_m1);
   ClearOverlay(chart_m5);
   if(cloud_handle!=INVALID_HANDLE) IndicatorRelease(cloud_handle);
}
