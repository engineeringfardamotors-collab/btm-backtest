#property strict
#property tester_indicator "BTM_PRO.ex5"
#include "BTML1Contract.mqh"

input string InpRun="";
input string InpEvidence="";
input string InpServer="";
input string InpGold="";
input int InpDecemberDay=7;
input int InpServerOffsetMinutes=9999;
input bool InpTickEpochIsUtc=false;
// Exact, ordered iCustom inputs from the independently verified Level 1 preset.
input string InpFirstLevelField="";
input string InpFirstLevelLabel="";
input string InpFirstLevelValue="";
input int InpLevelParameterIndex=-1;
input string InpIntegerInputs=""; // Ordered typed inputs: i:integer|b:0|s:text|d:decimal
// A publication key must distinguish a re-render from a new publication.
input string InpIdentityObject="";
input string InpDirectionObject="";
input string InpBarTimeObject="";
input string InpBuyText="BUY";
input string InpSellText="SELL";
input string InpArrowPattern="";
input string InpEnPattern="";
input string InpSlPattern="";
input string InpTpPattern="";
input int InpMaxObservedTargets=20;
input bool InpHasVerifiedBoundaryWitness=false;
input string InpBoundaryObject=""; // Optional verified non-content generation marker

int output=INVALID_HANDLE, indicator=INVALID_HANDLE;
datetime day=0;
long tick_seq=0, signals=0, levels=0, issues=0, owner=0, previous_ms=0;
string boundary_key="";
L1Publication publication;
bool io_ok=true, have_boundary=false, tester_finished=false;
double observed[];

bool WriteLine(const string line)
{
   if(!io_ok || output==INVALID_HANDLE) return false;
   uchar bytes[];
   int n=StringToCharArray(line+"\n",bytes,0,WHOLE_ARRAY,CP_UTF8)-1;
   if(n<1 || FileWriteArray(output,bytes,0,n)!=(uint)n)
   {
      io_ok=false;
      Print("BTML1: write failed; journal is incomplete");
   }
   return io_ok;
}

string ReadLabel(const string name)
{
   if(name=="" || ObjectFind(0,name)<0) return "";
   return ObjectGetString(0,name,OBJPROP_TEXT);
}

bool IntegerText(const string text)
{
   int n=StringLen(text),start=StringSubstr(text,0,1)=="-" ? 1 : 0;
   if(n<=start || n>15) return false;
   for(int i=start;i<n;i++) if(StringGetCharacter(text,i)<'0' || StringGetCharacter(text,i)>'9') return false;
   return true;
}

bool DecimalText(const string text)
{
   int n=StringLen(text),start=StringSubstr(text,0,1)=="-" ? 1 : 0;
   if(n<=start || n>25) return false;
   int dots=0,digits=0;
   for(int i=start;i<n;i++)
   {
      ushort c=StringGetCharacter(text,i);
      if(c=='.') dots++;
      else if(c>='0' && c<='9') digits++;
      else return false;
   }
   return dots<=1 && digits>0;
}

bool HasToken(const string pattern,const string token)
{
   return StringFind(pattern,token)>=0;
}

bool BuildInputs(MqlParam &args[])
{
   string fields[];
   int n=StringSplit(InpIntegerInputs,'|',fields);
   if(n<=0 || InpLevelParameterIndex<0 || InpLevelParameterIndex>=n) return false;
   ArrayResize(args,n+1);
   args[0].type=TYPE_STRING;
   args[0].string_value="BTM_PRO";
   for(int i=0;i<n;i++)
   {
      string kind=StringSubstr(fields[i],0,2), value=StringSubstr(fields[i],2);
      if(i==InpLevelParameterIndex && (kind!="i:" || value!=InpFirstLevelValue)) return false;
      if(kind=="i:" && IntegerText(value)) { args[i+1].type=TYPE_INT; args[i+1].integer_value=StringToInteger(value); }
      else if(kind=="b:" && (value=="0" || value=="1")) { args[i+1].type=TYPE_BOOL; args[i+1].integer_value=StringToInteger(value); }
      else if(kind=="d:" && DecimalText(value)) { args[i+1].type=TYPE_DOUBLE; args[i+1].double_value=StringToDouble(value); }
      else if(kind=="s:") { args[i+1].type=TYPE_STRING; args[i+1].string_value=value; }
      else return false;
   }
   return true;
}

// Receipt is an operator attestation, not automatic vendor verification.
uchar receipt[];
bool MatchEvidence()
{
   if(!L1Read(L1_ROOT+"evidence\\"+InpEvidence+".tsv",receipt)) return false;
   string lines[],f[];
   if(!L1Lines(L1Text(receipt),lines) || ArraySize(lines)!=1 || L1Fields(lines[0],f)!=26) return false;
   return f[0]=="E" && f[1]==InpEvidence && f[2]==InpServer && f[3]==InpGold &&
      f[4]==StringFormat("2026-12-%02d",InpDecemberDay) && f[5]==(string)InpServerOffsetMinutes &&
      f[6]==(InpTickEpochIsUtc ? "utc" : "server") && f[7]==InpFirstLevelField && f[8]==InpFirstLevelLabel &&
      f[9]==InpFirstLevelValue && f[10]==(string)InpLevelParameterIndex && f[11]==InpIntegerInputs &&
      f[12]==InpIdentityObject && f[13]==InpDirectionObject && f[14]==InpBarTimeObject &&
      f[15]==InpArrowPattern && f[16]==InpEnPattern && f[17]==InpSlPattern && f[18]==InpTpPattern &&
      f[19]==(string)InpMaxObservedTargets && f[20]!="" && f[21]!="" && f[22]!="" &&
      f[23]==InpBuyText+"|"+InpSellText+"|"+(InpHasVerifiedBoundaryWitness ? InpBoundaryObject : "") &&
      f[24]==InpRun && f[25]!="";
}

int OnInit()
{
   if(!MQLInfoInteger(MQL_TESTER) || !MQLInfoInteger(MQL_VISUAL_MODE) || MQLInfoInteger(MQL_OPTIMIZATION))
   { Print("BTML1: local visual Strategy Tester only"); return INIT_FAILED; }
   MqlParam params[];
   if(_Period!=PERIOD_M1 || _Symbol!=InpGold || AccountInfoString(ACCOUNT_SERVER)!=InpServer ||
      !L1Token(InpGold) || !L1Token(InpServer) || !L1Token(InpRun) || !L1Token(InpEvidence) ||
      InpDecemberDay<7 || InpDecemberDay>11 || InpServerOffsetMinutes<-840 || InpServerOffsetMinutes>840 ||
      InpFirstLevelField=="" || InpFirstLevelLabel=="" || InpIdentityObject=="" || InpDirectionObject=="" ||
      InpBarTimeObject=="" || InpBuyText==InpSellText || InpMaxObservedTargets<1 || InpMaxObservedTargets>200 ||
      (InpArrowPattern!="" && !HasToken(InpArrowPattern,"{key}")) ||
      !HasToken(InpEnPattern,"{key}") || !HasToken(InpSlPattern,"{key}") ||
      !HasToken(InpTpPattern,"{key}") || !HasToken(InpTpPattern,"{n}") ||
      (InpHasVerifiedBoundaryWitness && InpBoundaryObject=="") || !BuildInputs(params))
   { Print("BTML1: missing verified Level 1 configuration, identity mapping or session clock"); return INIT_PARAMETERS_INCORRECT; }
   if(!MatchEvidence())
   { Print("BTML1: missing or mismatched evidence receipt"); return INIT_PARAMETERS_INCORRECT; }
   day=D'2026.12.01 00:00:00'+(InpDecemberDay-1)*86400;
   // Do not attach this EA to a chart/template that already loads BTM.
   if(ChartIndicatorsTotal(0,0)!=0)
   { Print("BTML1: use an empty tester template; exactly one indicator instance is required"); return INIT_FAILED; }
   indicator=IndicatorCreate(_Symbol,PERIOD_M1,IND_CUSTOM,ArraySize(params),params);
   if(indicator==INVALID_HANDLE || !ChartIndicatorAdd(0,0,indicator))
   { Print("BTML1: could not mount configured BTM instance, error ",GetLastError()); return INIT_FAILED; }
   string path=L1_ROOT+InpRun+"\\capture.tsv";
   if(FileIsExist(path,FILE_COMMON)) { Print("BTML1: use a new run ID"); return INIT_FAILED; }
   output=FileOpen(path,FILE_COMMON|FILE_WRITE|FILE_BIN);
   if(output==INVALID_HANDLE) { Print("BTML1: could not open journal, error ",GetLastError()); return INIT_FAILED; }
   ArrayResize(observed,InpMaxObservedTargets+2);
   WriteLine("H\t"+L1_RAW+"\t"+InpRun+"\ttester\t"+InpServer+"\t"+InpGold+"\t"+
      StringFormat("2026-12-%02d",InpDecemberDay)+"\t"+(string)InpServerOffsetMinutes+"\t"+
      (InpTickEpochIsUtc ? "utc" : "server")+"\t9\t26\t52\t26\t"+InpEvidence);
   string fingerprint=L1Hash(receipt);
   if(fingerprint=="") return INIT_FAILED;
   WriteLine("V\t"+fingerprint);
   return io_ok ? INIT_SUCCEEDED : INIT_FAILED;
}

void Flag(const string why)
{
   if(WriteLine("Q\t"+(string)tick_seq+"\t"+why)) issues++;
}

void Cloud(const datetime at,datetime &display,datetime &ref,double &a,double &b)
{
   MqlRates rates[];
   int shift=iBarShift(_Symbol,PERIOD_M5,at,false);
   if(shift<0) return;
   datetime bar=iTime(_Symbol,PERIOD_M5,shift);
   if(bar<=0 || at<bar || at>=bar+300) return;
   display=bar;
   if(CopyRates(_Symbol,PERIOD_M5,shift+26,52,rates)!=52 || !SeriesInfoInteger(_Symbol,PERIOD_M5,SERIES_SYNCHRONIZED)) return;
   ref=rates[51].time;
   if(ref<=0 || ref>=display) { ref=0; return; }
   double hi9=0,lo9=DBL_MAX,hi26=0,lo26=DBL_MAX,hi52=0,lo52=DBL_MAX;
   for(int i=0;i<52;i++)
   {
      double hi=rates[i].high,lo=rates[i].low;
      if(!L1PriceOK(hi) || !L1PriceOK(lo) || hi<lo || rates[i].time+300>display ||
         (i>0 && rates[i].time<=rates[i-1].time)) return;
      hi52=MathMax(hi52,hi); lo52=MathMin(lo52,lo);
      if(i>=26) { hi26=MathMax(hi26,hi); lo26=MathMin(lo26,lo); }
      if(i>=43) { hi9=MathMax(hi9,hi); lo9=MathMin(lo9,lo); }
   }
   a=(hi9+lo9+hi26+lo26)/4;
   b=(hi52+lo52)/2;
}

string ObjectNameFor(string pattern,const string key,const int target=0)
{
   StringReplace(pattern,"{key}",key);
   StringReplace(pattern,"{n}",(string)target);
   return pattern;
}

void Level(const int slot,const string label,const string name)
{
   double price=0;
   if(ObjectFind(0,name)>=0)
   {
      ENUM_OBJECT kind=(ENUM_OBJECT)ObjectGetInteger(0,name,OBJPROP_TYPE);
      if((kind!=OBJ_HLINE && kind!=OBJ_TREND) || !ObjectGetDouble(0,name,OBJPROP_PRICE,0,price) || !L1PriceOK(price)) price=0;
   }
   if(price==observed[slot]) return;
   if(WriteLine("L\t"+(string)owner+"\t"+(string)tick_seq+"\t"+label+"\t"+L1Price(price,_Digits)))
   { observed[slot]=price; levels++; }
}

void OnTick()
{
   if(!io_ok || output==INVALID_HANDLE) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || tick.time_msc<=0) return;
   long ms=tick.time_msc;
   long start=((long)day+23400+(InpTickEpochIsUtc ? 0 : InpServerOffsetMinutes*60))*1000;
   if(!L1InSession(ms,day,InpServerOffsetMinutes,InpTickEpochIsUtc))
   {
      if(ms<start && InpHasVerifiedBoundaryWitness)
      {
         boundary_key=ReadLabel(InpBoundaryObject);
         have_boundary=L1Token(boundary_key);
      }
      return;
   }
   if(ms<previous_ms)
   {
      Flag("TICK_ORDER_UNCERTAIN");
      publication.Gap(); have_boundary=false; owner=0;
      return;
   }
   previous_ms=ms;
   datetime at=(datetime)(ms/1000+(InpTickEpochIsUtc ? InpServerOffsetMinutes*60 : 0));
   tick_seq++;
   string key=ReadLabel(InpIdentityObject), direction=ReadLabel(InpDirectionObject);
   string stamp=ReadLabel(InpBarTimeObject);
   datetime bar=stamp=="" ? 0 : StringToTime(stamp);
   string side=direction==InpBuyText ? "BUY" : (direction==InpSellText ? "SELL" : "");
   string frame=BarsCalculated(indicator)<=0 ? "NOT_READY" :
      (L1Token(key) && (key=="NONE" || (side!="" && bar>0 && bar<=at && L1BarExists(_Symbol,PERIOD_M1,bar))) ? "READY" : "UNREADABLE");
   double bid=tick.bid, ask=tick.ask;
   bool crossed=L1PriceOK(bid) && L1PriceOK(ask) && ask<bid;
   if(crossed) { bid=0; ask=0; }
   if(!WriteLine("T\t"+(string)tick_seq+"\t"+(string)ms+"\t"+L1Price(bid,_Digits)+"\t"+L1Price(ask,_Digits)+"\t"+frame)) return;
   if(crossed) Flag("INVALID_QUOTE");
   if(frame!="READY")
   {
      // A render gap can hide more than one publication; the next frame is a baseline.
      if(frame=="UNREADABLE") Flag("PUBLICATION_FRAME_UNREADABLE");
      publication.Gap(); have_boundary=false; owner=0;
      return;
   }
   string marker=InpHasVerifiedBoundaryWitness && have_boundary ? ReadLabel(InpBoundaryObject) : "";
   bool boundary_proved=have_boundary && marker==key && marker!=boundary_key;
   have_boundary=false;
   string change=publication.Observe(key,boundary_proved);
   if(key=="NONE") { owner=0; return; }
   if(change!="" && change!="NEW") { owner=0; Flag(change); return; }
   if(change=="NEW")
   {
      owner=0;
      datetime arrow_time=0,display=0,ref=0;
      double arrow_price=0,a=0,b=0;
      long code=0;
      string arrow=ObjectNameFor(InpArrowPattern,key);
      if(arrow!="" && ObjectFind(0,arrow)>=0)
      {
         ENUM_OBJECT kind=(ENUM_OBJECT)ObjectGetInteger(0,arrow,OBJPROP_TYPE);
         if(kind==OBJ_ARROW || kind==OBJ_ARROW_BUY || kind==OBJ_ARROW_SELL)
         {
            arrow_time=(datetime)ObjectGetInteger(0,arrow,OBJPROP_TIME,0);
            arrow_price=ObjectGetDouble(0,arrow,OBJPROP_PRICE,0);
            code=kind==OBJ_ARROW ? ObjectGetInteger(0,arrow,OBJPROP_ARROWCODE) : (kind==OBJ_ARROW_BUY ? 233 : 234);
            if(arrow_time<bar || arrow_time>=bar+60 || arrow_time>at || !L1PriceOK(arrow_price))
            { Flag("ARROW_UNVERIFIED"); arrow_time=0; arrow_price=0; code=0; }
         }
      }
      Cloud(at,display,ref,a,b);
      string why;
      int precision=(int)MathMin(_Digits+2,16);
      // Compare at exported precision so the evidence reproduces the verdict.
      string sa=L1Price(a,precision),sb=L1Price(b,precision);
      string status=L1Verdict(side,StringToDouble(L1Price(bid,_Digits)),StringToDouble(sa),StringToDouble(sb),why);
      if(!WriteLine("S\t"+(string)tick_seq+"\t"+side+"\t"+(string)(long)bar+"\t"+(string)(long)arrow_time+
         "\t"+L1Price(arrow_price,_Digits)+"\t"+(string)code+"\t"+(string)(long)display+"\t"+(string)(long)ref+
         "\t"+sa+"\t"+sb+"\t"+status+"\t"+why)) return;
      ArrayInitialize(observed,0);
      owner=tick_seq; signals++;
      Print("BTML1 signal_id=",InpRun,":",owner," tick_ms=",ms," cloud=",status," reason=",why);
   }
   if(owner<=0) return;
   Level(0,"EN",ObjectNameFor(InpEnPattern,key));
   Level(1,"SL",ObjectNameFor(InpSlPattern,key));
   for(int n=1;n<=InpMaxObservedTargets;n++) Level(n+1,"TP"+(string)n,ObjectNameFor(InpTpPattern,key,n));
}

double OnTester()
{
   if(output!=INVALID_HANDLE && io_ok)
   {
      tester_finished=WriteLine("Z\t"+(string)tick_seq+"\t"+(string)signals+"\t"+(string)levels+"\t"+(string)issues);
      FileFlush(output);
   }
   return 0;
}

void OnDeinit(const int reason)
{
   if(output!=INVALID_HANDLE)
   {
      if(!tester_finished) Print("BTML1: tester did not finalize the capture");
      FileClose(output); output=INVALID_HANDLE;
   }
   if(indicator!=INVALID_HANDLE) IndicatorRelease(indicator);
}
