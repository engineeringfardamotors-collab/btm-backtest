// Read-only BTM chart observer. Default operation is a local visual Strategy Tester run.
#property strict
#property tester_indicator "BTM_PRO.ex5"
#property description "Archive observed BTM objects and observation coverage"

input string InpSubdir="btm";
input string InpFileTag="";
input int InpMaxTp=20; // legacy CSV only; the raw archive includes every numbered object
input bool InpDebug=false;
input int InpFilterStrength=4;
input int InpSignalType=2;
input int InpL4Mode=2;
input int InpHistoryBars=300;
input bool InpAllowLiveCapture=false; // observation only, no order operations
input datetime InpRequestedFrom=0;    // optional coverage metadata, broker server time
input datetime InpRequestedTo=0;
input int InpGapSeconds=300;         // report gaps between ticks, including market closures
input bool InpLegacyCsv=true;        // also write the old harvest_*.csv (disable for long batch runs)

int handle=INVALID_HANDLE, journal=INVALID_HANDLE, revision=0, write_errors=0;
string legacy_file, run_id, source, prefix, previous_objects;
const string legacy_header="signal_time,direction,score,entry,sl,R,risk_pct,tp1,tp2,tp3,tp4,tp5,tp6,tp7,tp8,tp9,tp10,tp_count,spread_at_signal,detected_at\n";
bool legacy_retry=false;
datetime replay_start=0,first_tick=0,last_tick=0,last_heartbeat=0,last_legacy=0,last_bar=0;
long tick_count=0,calculation_failures=0,gaps=0;
int calculated=0,max_calculated=0;
bool panel_seen=false, panel_now=false, calc_ok=false, has_frame=false;

string Stamp(datetime t) { return t>0 ? TimeToString(t,TIME_DATE|TIME_SECONDS) : ""; }
string Q(string s)
  {
   StringReplace(s,"\\","\\\\"); StringReplace(s,"\"","\\\"");
   for(int i=StringLen(s)-1;i>=0;i--)
     {
      ushort c=StringGetCharacter(s,i);
      if(c<32) s=StringSubstr(s,0,i)+StringFormat("\\u%04x",c)+StringSubstr(s,i+1);
     }
   return "\""+s+"\"";
  }
string T(datetime t) { return t>0 ? Q(Stamp(t)) : "null"; }
string Bool(bool b) { return b ? "true" : "false"; }
string Price(double x) { return DoubleToString(x,_Digits); }
bool WriteEvent(string body)
  {
   ResetLastError();
   string line=prefix+body+"}\n";
   uint written=FileWriteString(journal,line);
   FileFlush(journal);
   if(written==0 || GetLastError()!=0)
     {
      write_errors++;
      PrintFormat("BTM journal write failed: %d",GetLastError());
      return false;
     }
   return true;
  }
void Coverage(string event,string extra="")
  {
   WriteEvent(",\"kind\":\"coverage\",\"event\":"+Q(event)+",\"observed_at\":"+T(last_tick)+
              ",\"requested_start\":"+T(InpRequestedFrom)+",\"requested_end\":"+T(InpRequestedTo)+
              ",\"observed_start\":"+T(first_tick)+",\"observed_end\":"+T(last_tick)+
              ",\"ticks\":"+(string)tick_count+",\"bars_calculated\":"+(string)calculated+
              ",\"max_bars_calculated\":"+(string)max_calculated+",\"calculation_ok\":"+Bool(calc_ok)+
              ",\"calculation_failures\":"+(string)calculation_failures+",\"panel_seen\":"+Bool(panel_seen)+
              ",\"panel_present\":"+Bool(panel_now)+",\"gap_count\":"+(string)gaps+
              ",\"gap_threshold_seconds\":"+(string)InpGapSeconds+",\"write_errors\":"+(string)write_errors+
              ",\"data_quality\":\"unknown\""+extra);
  }

// Get properties from this object only. Missing anchors are null; never substitute
// endpoint 2 for endpoint 1. Include presentation properties used by the reviewer.
string ObjectJSON(string name)
  {
   ENUM_OBJECT type=(ENUM_OBJECT)ObjectGetInteger(0,name,OBJPROP_TYPE);
   string s="{\"name\":"+Q(name)+",\"type\":"+Q(EnumToString(type))+
            ",\"subwindow\":"+(string)ObjectFind(0,name);
   for(int k=0;k<3;k++)
     {
      datetime t=(datetime)ObjectGetInteger(0,name,OBJPROP_TIME,k);
      double p=ObjectGetDouble(0,name,OBJPROP_PRICE,k);
      string n=(string)(k+1);
      s+=",\"time"+n+"\":"+T(t)+",\"price"+n+"\":"+(p!=0.0 ? Price(p) : "null");
     }
   return s+",\"text\":"+Q(ObjectGetString(0,name,OBJPROP_TEXT))+
          ",\"tooltip\":"+Q(ObjectGetString(0,name,OBJPROP_TOOLTIP))+
          ",\"arrow_code\":"+(string)ObjectGetInteger(0,name,OBJPROP_ARROWCODE)+
          ",\"anchor\":"+(string)ObjectGetInteger(0,name,OBJPROP_ANCHOR)+
          ",\"color\":"+(string)ObjectGetInteger(0,name,OBJPROP_COLOR)+
          ",\"style\":"+(string)ObjectGetInteger(0,name,OBJPROP_STYLE)+
          ",\"width\":"+(string)ObjectGetInteger(0,name,OBJPROP_WIDTH)+
          ",\"ray_right\":"+Bool((bool)ObjectGetInteger(0,name,OBJPROP_RAY_RIGHT))+
          ",\"create_time\":"+T((datetime)ObjectGetInteger(0,name,OBJPROP_CREATETIME))+"}";
  }
string ChartObjects()
  {
   string names[];
   int count=0, total=ObjectsTotal(0);
   for(int i=0;i<total;i++)
     {
      string n=ObjectName(0,i);
      if(StringFind(n,"l4_")!=0 && StringFind(n,"level_")!=0) continue;
      ArrayResize(names,count+1,64);
      // Stable name order avoids a revision caused only by chart enumeration order.
      int j=count++;
      while(j>0 && StringCompare(names[j-1],n)>0) { names[j]=names[j-1]; j--; }
      names[j]=n;
     }
   string result="[";
   for(int j=0;j<count;j++) result+=(j==0 ? "" : ",")+ObjectJSON(names[j]);
   return result+"]";
  }
string DashValue(string name)
  {
   string s=ObjectGetString(0,name,OBJPROP_TEXT);
   int colon=StringFind(s,":");
   if(colon<0) return "";
   s=StringSubstr(s,colon+1); StringTrimLeft(s); StringTrimRight(s);
   return s;
  }
double AnchoredPrice(string name,datetime sig)
  {
   if(ObjectFind(0,name)<0 || (ENUM_OBJECT)ObjectGetInteger(0,name,OBJPROP_TYPE)!=OBJ_TREND ||
      (datetime)ObjectGetInteger(0,name,OBJPROP_TIME,0)!=sig) return 0;
   return ObjectGetDouble(0,name,OBJPROP_PRICE,0);
  }
int OpenLegacy()
  {
   int h=FileOpen(legacy_file,FILE_READ|FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON);
   if(h==INVALID_HANDLE) return h;
   if(FileSize(h)==0 && FileWriteString(h,legacy_header)==0) { FileClose(h); return INVALID_HANDLE; }
   FileSeek(h,0,SEEK_END);
   return h;
  }
// Export one compatible row only after the panel and every included trend line
// identify the same signal. An older common anchor is never a fallback identity.
void WriteLegacy(datetime now,string spread)
  {
   string dt=DashValue("l4_dash_time");
   if(StringLen(dt)<16) return;
   datetime sig=StringToTime(dt);
   if((dt!=TimeToString(sig,TIME_DATE|TIME_MINUTES) && dt!=Stamp(sig)) || sig<replay_start || sig<=last_legacy || sig>now) return;
   string dir=DashValue("l4_dash_signal"), score=DashValue("l4_dash_score");
   int slash=StringFind(score,"/");
   if(slash>=0) score=StringSubstr(score,0,slash);
   StringTrimRight(score);
   if((dir!="BUY" && dir!="SELL") || StringLen(score)==0 || InpMaxTp<10) return;
   for(int i=0;i<StringLen(score);i++)
      if(StringGetCharacter(score,i)<'0' || StringGetCharacter(score,i)>'9') return;
   if(StringToInteger(score)>100) return;
   string hist="l4_hist_"+Stamp(sig)+"_score";
   if(ObjectFind(0,hist)>=0 && ((datetime)ObjectGetInteger(0,hist,OBJPROP_TIME,0)!=sig ||
      ObjectGetString(0,hist,OBJPROP_TEXT)!=(dir=="BUY" ? "B " : "S ")+score)) return;
   double ep=AnchoredPrice("level_ep",sig),sl=AnchoredPrice("level_sl",sig);
   int side=dir=="BUY" ? 1 : -1;
   if(ep<=0 || sl<=0 || (ep-sl)*side<=0) return;
   string tps="";
   double previous=ep;
   for(int i=1;i<=10;i++)
     {
      string n="level_tp"+(string)i;
      double p=AnchoredPrice(n,sig);
      if(p<=0 || (p-previous)*side<=0) return;
      tps+=","+Price(p); previous=p;
     }
   int h=OpenLegacy();
   if(h==INVALID_HANDLE) { write_errors++; legacy_retry=true; return; }
   double r=MathAbs(ep-sl);
   ResetLastError();
   bool ok=FileWriteString(h,TimeToString(sig,TIME_DATE|TIME_MINUTES)+","+dir+","+score+","+Price(ep)+","+Price(sl)+","+Price(r)+","+DoubleToString(100*r/ep,4)+tps+",10,"+spread+","+Stamp(now)+"\n")>0;
   FileFlush(h);
   ok=ok && GetLastError()==0;
   FileClose(h);
   if(ok) last_legacy=sig; else { write_errors++; legacy_retry=true; }
  }
int OnInit()
  {
   bool tester=(bool)MQLInfoInteger(MQL_TESTER);
   if((tester && (!MQLInfoInteger(MQL_VISUAL_MODE) || MQLInfoInteger(MQL_OPTIMIZATION))) || (!tester && !InpAllowLiveCapture))
     { Print("Select a local visual test, or explicitly enable read-only chart capture"); return INIT_FAILED; }
   if(InpGapSeconds<=0 || (InpRequestedTo>0 && InpRequestedFrom>InpRequestedTo)) return INIT_PARAMETERS_INCORRECT;
   string tf=EnumToString(_Period); StringReplace(tf,"PERIOD_","");
   string tag=InpFileTag=="" ? (tester ? "replay" : "live") : InpFileTag;
   source=tester ? "tester_replay" : "live_capture";
   string base=_Symbol+"_"+tf+"_"+tag;
   legacy_file=InpSubdir+"\\harvest_"+base+".csv";
   run_id=(string)ChartID()+"_"+(string)GetTickCount64()+"_"+(string)GetMicrosecondCount();
   string filename=InpSubdir+"\\observations_"+base+"_"+run_id+".jsonl";
   if(FileIsExist(filename,FILE_COMMON)) return INIT_FAILED;
   journal=FileOpen(filename,FILE_READ|FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON|FILE_SHARE_READ,0,CP_UTF8);
   if(journal==INVALID_HANDLE || FileSize(journal)!=0) { Print("Cannot create new journal: ",filename); return INIT_FAILED; }
   prefix="{\"schema_version\":1,\"server\":"+Q(AccountInfoString(ACCOUNT_SERVER))+",\"symbol\":"+Q(_Symbol)+
          ",\"tf\":"+Q(tf)+",\"source\":"+Q(source)+",\"run_id\":"+Q(run_id);
   Coverage("start");
   replay_start=TimeCurrent();
   if(tester)
     {
      TesterHideIndicators(false);
      if(InpLegacyCsv)
        {
         int legacy=OpenLegacy();
         if(legacy==INVALID_HANDLE) { write_errors++; Coverage("legacy_open_error"); }
         else FileClose(legacy);
        }
     }
   handle=iCustom(_Symbol,_Period,"BTM_PRO",InpFilterStrength,InpSignalType,
                  "------- LEVEL 4 / BTM PRO -------",InpL4Mode,InpHistoryBars,true);
   if(handle==INVALID_HANDLE || !ChartIndicatorAdd(0,0,handle))
     { int err=GetLastError(); Coverage("indicator_error",",\"error_code\":"+(string)err); Print("BTM indicator initialization failed: ",err); return INIT_FAILED; }
   Print("BTM journal: Common/Files/",filename);
   return INIT_SUCCEEDED;
  }
void OnTick()
  {
   datetime now=TimeCurrent(), prior=last_tick;
   last_tick=now; if(first_tick==0) first_tick=now;
   tick_count++;
   if(prior>0 && now-prior>InpGapSeconds)
     { gaps++; Coverage("tick_gap",",\"previous_tick\":"+T(prior)); }
   double buf[1];
   bool prev_calc=calc_ok, prev_panel=panel_now;
   calc_ok=CopyBuffer(handle,0,0,1,buf)==1;
   if(!calc_ok) calculation_failures++;
   calculated=BarsCalculated(handle); max_calculated=MathMax(max_calculated,calculated);
   // BTM publishes a signal on a closed bar. Reading every chart object is expensive,
   // so it is done on the first tick of each new bar (and while a legacy row is pending)
   // instead of on every tick of a six-month replay.
   datetime bar=iTime(_Symbol,_Period,0);
   bool new_bar=bar!=0 && bar!=last_bar;
   if(new_bar || legacy_retry || !has_frame)
     {
      last_bar=bar;
      panel_now=ObjectFind(0,"l4_dash_time")>=0; if(panel_now) panel_seen=true;
      string objects=ChartObjects();
      bool changed=!has_frame || objects!=previous_objects;
      if(changed || legacy_retry)
        {
         MqlTick tick; bool quoted=SymbolInfoTick(_Symbol,tick) && tick.ask>0 && tick.bid>0 && tick.ask>=tick.bid;
         string spread=quoted ? Price(tick.ask-tick.bid) : "null";
         if(changed)
           {
            if(!WriteEvent(",\"kind\":\"frame\",\"revision\":"+(string)(revision+1)+",\"observed_at\":"+T(now)+
                           ",\"spread\":"+spread+",\"objects\":"+objects)) return;
            has_frame=true; previous_objects=objects; revision++;
            if(InpDebug) PrintFormat("BTM revision %d, %s",revision,Stamp(now));
           }
         legacy_retry=false;
         if(source=="tester_replay" && InpLegacyCsv) WriteLegacy(now,quoted ? spread : "");
        }
     }
   if(now-last_heartbeat>=300 || prev_calc!=calc_ok || prev_panel!=panel_now)
     { Coverage("status"); last_heartbeat=now; }
  }
void OnDeinit(const int reason)
  {
   if(journal!=INVALID_HANDLE)
     { Coverage("end",",\"deinit_reason\":"+(string)reason); FileClose(journal); }
   if(handle!=INVALID_HANDLE) IndicatorRelease(handle);
  }
