#property strict
#property version "1.00"
#property description "Read-only historical review on a normal chart. Replay uses published bitmap frames."
#include "BTMReviewBundle.mqh"
#include "BTMReviewBitmap.mqh"

input string InpBundle="latest";  // Folder under Common/Files/btm/review
const string P="BTMReview.", O="BTMReview.level.";
const int PAGE=4;
string gates[]={"ALL","core","base","plus_m15","mtf"};
string statuses[]={"PASS","FAIL","FILTERED","UNKNOWN","MARGINAL"};
int chosen=-1,gate=0,status=0,pair=-1,page=0,metric_page=0;
int order[];
bool loaded=false,all_lines=false,excluded=false,nav_changed=false;
long original_scroll=0,child=0;
string replay_symbol="",frame_resource="",view="signal",hidden_view="signal",notice="",query="";
int last_w=0,last_h=0,direction_filter=0;
bool current_symbol=true,compact=false;
string directions[]={"ALL","BUY","SELL"},date_from="",date_to="";
datetime from_time=0,to_time=0;
long signal_chart=0; string signal_chart_symbol="";
datetime pending_time=0; int pending_tries=0;
string child_buttons[]={"prev","next","signal","decision","result","mode","policy","reset"};

string GateValue(const int i)
  {
   switch(gate) { case 1:return cases[i].core; case 2:return cases[i].base; case 3:return cases[i].plus_m15; case 4:return cases[i].mtf; }
   return "ALL";
  }
bool InScope(const int i)
  {
   return (!current_symbol || cases[i].symbol==_Symbol) && (!direction_filter || cases[i].direction==directions[direction_filter]) &&
          (!from_time || cases[i].signal>=from_time) && (!to_time || cases[i].signal<=to_time);
  }
bool Included(const int i) { return InScope(i) && (gate==0 || GateValue(i)==statuses[status]); }
string ChartTF() { string s=EnumToString(_Period); StringReplace(s,"PERIOD_",""); return s; }
bool SameChart(const int i) { return cases[i].symbol==_Symbol; }
string Mode() { return pair>=0 ? pairs[pair].mode : "-"; }
string Policy() { return pair>=0 ? pairs[pair].policy : "-"; }
void SortOrder()
  {
   int n=ArraySize(cases); ulong keys[];
   ArrayResize(keys,n); ArrayResize(order,n);
   for(int i=0;i<n;i++) keys[i]=((ulong)cases[i].signal<<32)|(uint)i;
   ArraySort(keys);
   for(int i=0;i<n;i++) order[i]=(int)(keys[i]&0xffffffff);
  }
void FirstIncluded()
  {
   chosen=-1;
   for(int k=0;k<ArraySize(order);k++)
     {
      int i=order[k]; if(!Included(i)) continue;
      if(chosen<0) chosen=i;
      if(SameChart(i)) { chosen=i; break; }
     }
  }
void Load()
  {
   chosen=-1; pair=-1; page=0; metric_page=0; ArrayFree(order);
   loaded=LoadBundle(InpBundle); notice=bundle_error;
   if(!loaded) return;
   SortOrder(); FirstIncluded(); if(ArraySize(pairs)>0) pair=0;
   for(int i=0;i<ArraySize(pairs);i++) if(pairs[i].mode=="indicator" && pairs[i].policy=="BASE") { pair=i; break; }
  }
void Widget(const long chart,const string key,const ENUM_OBJECT type,const int x,const int y,const int width,
            const int height,const string caption,const string tip="")
  {
   string name=P+key;
   if(ObjectFind(chart,name)<0 && !ObjectCreate(chart,name,type,0,0,0)) return;
   ObjectSetInteger(chart,name,OBJPROP_CORNER,CORNER_LEFT_UPPER);
   ObjectSetInteger(chart,name,OBJPROP_XDISTANCE,x); ObjectSetInteger(chart,name,OBJPROP_YDISTANCE,y);
   ObjectSetInteger(chart,name,OBJPROP_SELECTABLE,false); ObjectSetInteger(chart,name,OBJPROP_HIDDEN,true);
   ObjectSetInteger(chart,name,OBJPROP_BACK,false);
   ObjectSetInteger(chart,name,OBJPROP_ZORDER,type==OBJ_RECTANGLE_LABEL ? 2 : 5);
   if(type!=OBJ_LABEL)
     {
      ObjectSetInteger(chart,name,OBJPROP_XSIZE,width); ObjectSetInteger(chart,name,OBJPROP_YSIZE,height);
      ObjectSetInteger(chart,name,OBJPROP_BGCOLOR,type==OBJ_RECTANGLE_LABEL ? C'23,31,41' : C'42,58,72');
      ObjectSetInteger(chart,name,OBJPROP_BORDER_COLOR,C'78,100,115');
     }
   if(type==OBJ_RECTANGLE_LABEL) { ObjectSetInteger(chart,name,OBJPROP_BORDER_TYPE,BORDER_FLAT); return; }
   ObjectSetInteger(chart,name,OBJPROP_COLOR,clrWhiteSmoke); ObjectSetInteger(chart,name,OBJPROP_FONTSIZE,8);
   ObjectSetString(chart,name,OBJPROP_FONT,"Segoe UI"); ObjectSetString(chart,name,OBJPROP_TEXT,caption);
   ObjectSetString(chart,name,OBJPROP_TOOLTIP,tip=="" ? caption : tip);
   if(type==OBJ_BUTTON) ObjectSetInteger(chart,name,OBJPROP_STATE,false);
  }
void Btn(const long chart,const string key,const int x,const int y,const int w,const string text,const string tip="")
  { Widget(chart,key,OBJ_BUTTON,x,y,w,21,text,tip); }
string OneLine(string s) { StringReplace(s,"\n"," "); StringReplace(s,"\r"," "); StringReplace(s,"\t"," "); return s; }
string Short(const string s,const int limit) { return StringLen(s)<=limit ? s : StringSubstr(s,0,limit-3)+"..."; }
void Label(const long chart,const string key,const int x,const int y,const string text,const int limit=69)
  { Widget(chart,key,OBJ_LABEL,x,y,0,0,Short(OneLine(text),limit),text); }
int list_rows[4];
void Panel()
  {
   if(compact) { Btn(0,"expand",6,18,118,"Show reviewer"); ChartRedraw(); return; }
   Widget(0,"panel",OBJ_RECTANGLE_LABEL,5,17,404,468,"");
   Label(0,"title",12,20,"BTM historical reviewer  |  "+InpBundle,44);
   Btn(0,"fold",302,19,35,"Hide"); Btn(0,"reload",340,19,62,"Reload");
   Widget(0,"query",OBJ_EDIT,12,44,212,21,query,"Exact ID or MT5 signal/decision time");
   ObjectSetInteger(0,P+"query",OBJPROP_READONLY,false);
   Btn(0,"find",228,44,56,"Find"); Btn(0,"jump",288,44,114,"Go to signal bar");
   Btn(0,"prev",12,68,54,"Prev"); Btn(0,"next",69,68,54,"Next"); Btn(0,"open",126,68,107,"Replay signal");
   Btn(0,"lines",236,68,102,all_lines ? "Lines: all" : "Lines: selected"); Btn(0,"reset",341,68,61,"Reset");
   Btn(0,"gate",12,92,105,"Filter: "+gates[gate]); Btn(0,"status",120,92,104,gate==0 ? "Status: any" : statuses[status]);
   Btn(0,"mode",227,92,85,Short(Mode(),13),"Mode: "+Mode()); Btn(0,"policy",315,92,87,Short(Policy(),13),"Policy: "+Policy());
   string identity="No selected case",timing="",flags="",summary="",mismatch="";
   if(loaded && chosen>=0)
     {
      ReviewCase c=cases[chosen];
      identity=c.id+"  |  "+c.symbol+" "+c.tf+"  |  "+c.direction+"  |  score "+c.score;
      timing="Signal "+TimeToString(c.signal,TIME_DATE|TIME_SECONDS)+"   Decision "+(c.decision>0 ? TimeToString(c.decision,TIME_MINUTES|TIME_SECONDS) : "-");
      flags="core "+c.core+"   base "+c.base+"   +M15 "+c.plus_m15+"   MTF "+c.mtf;
      summary=view=="outcome" ? c.summary : "Case summary hidden until Show outcome";
      mismatch="Signal TF "+c.tf+"  |  Display TF "+ChartTF();
      if(!SameChart(chosen)) mismatch+="  |  Overlay requires "+c.symbol;
      else if(c.tf!=ChartTF()) mismatch+="  |  Mismatch: overlays use signal timestamps";
     }
   Label(0,"identity",12,119,identity); Label(0,"time",12,136,timing); Label(0,"flags",12,153,flags);
   Label(0,"summary",12,170,summary); Label(0,"mismatch",12,187,mismatch);
   int included=0,universe=0,n=ArraySize(order);
   for(int i=0;i<n;i++) if(InScope(i)) { universe++; if(Included(i)) included++; }
   int total=excluded ? universe-included : included,pages=(total+PAGE-1)/PAGE;
   page=(int)MathMax(0,MathMin(page,pages-1));
   Btn(0,"list",12,206,213,(excluded ? "Excluded " : "Included ")+(string)total+"  |  "+(excluded ? "Included " : "Excluded ")+(string)(universe-total));
   Btn(0,"pageback",228,206,36,"<"); Label(0,"page",273,208,(string)(pages==0 ? 0 : page+1)+" / "+(string)pages); Btn(0,"pagefwd",366,206,36,">");
   ArrayInitialize(list_rows,-1); int pos=0;
   for(int k=0;k<n;k++)
     {
      int i=order[k]; if(!InScope(i) || Included(i)==excluded) continue;
      int slot=pos++-page*PAGE; if(slot<0) continue; if(slot>=PAGE) break;
      list_rows[slot]=i;
     }
   for(int k=0;k<PAGE;k++)
     {
      int i=list_rows[k]; string text="";
      if(i>=0) text=(chosen==i ? "> " : "")+(gate==0 ? cases[i].core : GateValue(i))+"  |  "+cases[i].symbol+"  "+TimeToString(cases[i].signal,TIME_DATE|TIME_MINUTES)+"  |  "+cases[i].id;
      Btn(0,"row"+(string)k,12,231+k*23,390,Short(text,70),text);
     }
   string metric=(loaded && pair>=0 && view=="outcome" ? pairs[pair].metrics : "");
   string flat=OneLine(metric); int chunks=(StringLen(flat)+54)/55;
   metric_page=(int)MathMax(0,MathMin(metric_page,chunks-1));
   Label(0,"metricTitle",12,329,"Dashboard  |  "+Mode()+" / "+Policy(),55);
   Btn(0,"metricback",327,325,35,"<"); Btn(0,"metricnext",367,325,35,">");
   Label(0,"metric",12,352,view!="outcome" ? "Metrics hidden until Show outcome" : (metric=="" ? "No published metrics" : StringSubstr(flat,metric_page*55,55)));
   Btn(0,"scope",12,375,124,current_symbol ? Short(_Symbol,16) : "All symbols");
   Btn(0,"direction",139,375,87,"Side: "+directions[direction_filter]); Btn(0,"m5",229,375,84,"Open M5");
   Btn(0,"result",316,375,86,view=="outcome" ? "Hide outcome" : "Show outcome");
   Label(0,"fromLbl",12,403,"From"); Widget(0,"from",OBJ_EDIT,44,399,112,21,date_from,"YYYY.MM.DD inclusive");
   Label(0,"toLbl",162,403,"To"); Widget(0,"to",OBJ_EDIT,183,399,113,21,date_to,"YYYY.MM.DD inclusive");
   Btn(0,"dates",300,399,102,"Apply dates");
   Label(0,"notice",12,431,notice); Label(0,"hint",12,458,"Find by ID or broker time. Click a row or an overlay to select.");
   ChartRedraw(0);
  }
void PriceLabel(const string name,const datetime t,const double price,const string text,const color ink)
  {
   if(!ObjectCreate(0,name,OBJ_TEXT,0,t,price)) return;
   ObjectSetString(0,name,OBJPROP_TEXT,text); ObjectSetInteger(0,name,OBJPROP_COLOR,ink);
   ObjectSetInteger(0,name,OBJPROP_ANCHOR,ANCHOR_LEFT_LOWER); ObjectSetInteger(0,name,OBJPROP_FONTSIZE,8);
   ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false); ObjectSetString(0,name,OBJPROP_TOOLTIP,text);
  }
void Overlay()
  {
   ObjectsDeleteAll(0,O);
   if(!loaded) return;
   for(int k=0;k<ArraySize(levels);k++)
     {
      ReviewLevel l=levels[k]; int i=l.owner;
      if(!SameChart(i) || (!Included(i) && i!=chosen)) continue;
      bool arrow=StringFind(l.role,"ARROW")==0,reference=l.role=="REF",decision=l.role=="DECISION";
      if(!arrow && !reference && !all_lines && i!=chosen) continue;
      string name=O+(string)k+"."+StringSubstr(cases[i].id,0,24);
      string label=l.role+" "+DoubleToString(l.price,_Digits);
      if(arrow || reference)
        {
         string d=cases[i].direction; StringToUpper(d);
         if(!ObjectCreate(0,name,OBJ_ARROW,0,l.start,l.price)) continue;
         int code=reference ? 159 : (d=="BUY" || d=="LONG" ? 233 : (d=="SELL" || d=="SHORT" ? 234 : 159));
         int observed=(int)StringToInteger(StringSubstr(l.role,6)); if(arrow && observed>=1 && observed<=255) code=observed;
         ObjectSetInteger(0,name,OBJPROP_ARROWCODE,code);
         label=(reference ? "REF " : "")+cases[i].direction+" "+cases[i].score;
         PriceLabel(name+".tag",l.start,l.price,label,l.ink);
        }
      else if(decision)
        {
         if(!ObjectCreate(0,name,OBJ_VLINE,0,l.start,0)) continue;
         PriceLabel(name+".tag",l.start,l.price,"Decision",l.ink);
        }
      else if(l.end>l.start)
        {
         if(!ObjectCreate(0,name,OBJ_TREND,0,l.start,l.price,l.end,l.price)) continue;
         ObjectSetInteger(0,name,OBJPROP_RAY_LEFT,false); ObjectSetInteger(0,name,OBJPROP_RAY_RIGHT,false);
         PriceLabel(name+".tag",l.end,l.price,label,l.ink);
        }
      else
        {
         if(!ObjectCreate(0,name,OBJ_TEXT,0,l.start,l.price)) continue;
         ObjectSetString(0,name,OBJPROP_TEXT,label);
        }
      ObjectSetInteger(0,name,OBJPROP_COLOR,l.ink); ObjectSetInteger(0,name,OBJPROP_STYLE,l.style); ObjectSetInteger(0,name,OBJPROP_WIDTH,l.width);
      ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false); ObjectSetInteger(0,name,OBJPROP_ZORDER,i==chosen ? 1 : 0);
      ObjectSetString(0,name,OBJPROP_TOOLTIP,cases[i].id+"  "+l.role+"  "+DoubleToString(l.price,_Digits));
     }
  }
void Navigate()
  {
   if(chosen<0) return;
   if(!SameChart(chosen)) { notice="Go to "+cases[chosen].symbol+" "+cases[chosen].tf+" for chart navigation."; return; }
   // The host is an ordinary historical chart. Replay never calls this for its chart.
   int shift=iBarShift(_Symbol,_Period,cases[chosen].signal,false);
   if(shift>=0 && cases[chosen].signal-iTime(_Symbol,_Period,shift)>=PeriodSeconds(_Period)) shift=-1;
   if(shift<0) { notice="Signal bar unavailable in host chart history"; return; }
   if(!nav_changed) { original_scroll=ChartGetInteger(0,CHART_AUTOSCROLL); nav_changed=true; }
   ChartSetInteger(0,CHART_AUTOSCROLL,false);
   int visible=(int)ChartGetInteger(0,CHART_VISIBLE_BARS);
   if(!ChartNavigate(0,CHART_END,-(int)MathMax(0,shift-visible/2))) notice="Host chart navigation failed";
  }

void OpenSignalM5()
  {
   if(chosen<0) return;
   if(SameChart(chosen) && _Period==PERIOD_M5) { Navigate(); return; }
   string sym=cases[chosen].symbol;
   if(signal_chart<=0 || ChartSymbol(signal_chart)!=sym || ChartPeriod(signal_chart)!=PERIOD_M5)
      signal_chart=ChartOpen(sym,PERIOD_M5);
   if(signal_chart==0) { notice="Cannot open M5 chart for "+sym; return; }
   signal_chart_symbol=sym; pending_time=cases[chosen].signal; pending_tries=40;
   ChartSetInteger(signal_chart,CHART_AUTOSCROLL,false); ChartSetInteger(signal_chart,CHART_BRING_TO_TOP,true);
  }
void PositionSignalM5()
  {
   if(pending_tries<=0) return;
   if(ChartSymbol(signal_chart)!=signal_chart_symbol || ChartPeriod(signal_chart)!=PERIOD_M5) { pending_tries=0; return; }
   int shift=iBarShift(signal_chart_symbol,PERIOD_M5,pending_time,false);
   if(shift>=0 && pending_time-iTime(signal_chart_symbol,PERIOD_M5,shift)<300)
     {
      int visible=(int)ChartGetInteger(signal_chart,CHART_VISIBLE_BARS);
      if(visible>0 && ChartNavigate(signal_chart,CHART_END,-(int)MathMax(0,shift-visible/2))) { pending_tries=0; return; }
     }
   if(--pending_tries==0) { notice="M5 history unavailable at requested signal"; Panel(); }
  }
bool OwnChild() { return child>0 && ChartSymbol(child)==replay_symbol; }
void ClearFrame()
  {
   if(OwnChild())
     {
      ObjectDelete(child,P+"frame");
      ObjectFind(child,P+"frame"); // drain the cross-chart queue before releasing the pixel buffer
     }
   if(frame_resource!="") { ResourceFree(frame_resource); frame_resource=""; }
  }
void CloseReplay()
  {
   ClearFrame();
   if(OwnChild()) ChartClose(child);
   child=0;
   if(replay_symbol!="")
     {
      // ChartClose is asynchronous. Do not delete a non-owned symbol on collision.
      if(SymbolSelect(replay_symbol,false) && CustomSymbolDelete(replay_symbol)) replay_symbol="";
     }
  }
bool OpenReplay()
  {
   if(OwnChild()) return true;
   CloseReplay();
   string candidate=StringFormat("BTMR_%I64X_%X",ChartID()&0xffffffff,(uint)GetMicrosecondCount());
   if(!CustomSymbolCreate(candidate,"BTMReview")) { notice="Cannot create an empty replay symbol: "+(string)GetLastError(); return false; }
   replay_symbol=candidate;
   // MT5 covers every graphical object with its waiting screen on a zero-bar symbol.
   // One fixed, non-market record initializes the canvas. No broker data is copied.
   MqlRates sentinel[1]; ZeroMemory(sentinel);
   sentinel[0].time=D'2000.01.03'; sentinel[0].open=sentinel[0].high=sentinel[0].low=sentinel[0].close=1.0;
   sentinel[0].tick_volume=1;
   if(!SymbolSelect(candidate,true) || CustomRatesUpdate(candidate,sentinel)!=1 || (child=ChartOpen(candidate,PERIOD_M1))==0) { notice="Cannot open replay chart: "+(string)GetLastError(); CloseReplay(); return false; }
   ChartSetInteger(child,CHART_SHOW,false); ChartSetInteger(child,CHART_COLOR_BACKGROUND,C'15,21,29');
   ChartSetInteger(child,CHART_SHOW_TRADE_LEVELS,false); ChartSetInteger(child,CHART_SHOW_TRADE_HISTORY,false);
   return true;
  }
void Replay(const bool focus=false)
  {
   if(!OwnChild()) return;
   ClearFrame();
   last_w=(int)ChartGetInteger(child,CHART_WIDTH_IN_PIXELS); last_h=(int)ChartGetInteger(child,CHART_HEIGHT_IN_PIXELS);
   string names[]={"Prev","Next","Signal","Decision",view=="outcome" ? "Hide outcome" : "Show outcome",Short(Mode(),12),Short(Policy(),15),"Reset"};
   int widths[]={48,48,55,66,96,88,112,54};
   int x=6,y=4;
   for(int k=0;k<ArraySize(names);k++)
     {
      if(x+widths[k]>last_w && x>6) { x=6; y+=24; }
      Btn(child,"r."+child_buttons[k],x,y,widths[k],names[k]); x+=widths[k]+4;
     }
   int top=y+48;
   string text="No selected case",file="";
   if(chosen>=0 && loaded)
     {
      text=cases[chosen].id+"  |  "+view+"  |  "+cases[chosen].symbol+" "+cases[chosen].tf;
      if(view=="outcome") text+="  |  "+Mode()+" / "+Policy();
      for(int i=0;i<ArraySize(screens);i++)
        {
         if(screens[i].owner!=chosen || screens[i].view!=view) continue;
         if(view=="outcome" && (screens[i].mode!=Mode() || screens[i].policy!=Policy())) continue;
         file=screens[i].file; break;
        }
      string error="";
      if(file=="") error="No published frame";
      else
        {
         frame_resource="::BTMR"+(string)ChartID();
         if(BitmapResource(file,frame_resource,last_w-12,last_h-top-4,error))
           {
            string name=P+"frame";
            if(ObjectCreate(child,name,OBJ_BITMAP_LABEL,0,0,0) && ObjectSetString(child,name,OBJPROP_BMPFILE,0,frame_resource))
              {
               ObjectSetInteger(child,name,OBJPROP_XDISTANCE,6); ObjectSetInteger(child,name,OBJPROP_YDISTANCE,top);
               ObjectSetInteger(child,name,OBJPROP_SELECTABLE,false); ObjectSetInteger(child,name,OBJPROP_STATE,false);
               ObjectSetString(child,name,OBJPROP_TOOLTIP,"\n");
              }
            else error="Cannot attach published frame";
           }
        }
      if(error!="") { text+="  |  "+error; notice=error; }
     }
   Label(child,"r.caption",7,y+25,text,120); ChartRedraw(child);
   if(focus) ChartSetInteger(child,CHART_BRING_TO_TOP,true);
  }
void Pick(const int index,const bool navigate=true)
  {
   chosen=index; view="signal"; hidden_view="signal"; notice="";
   if(chosen>=0) { query=cases[chosen].id; if(navigate) Navigate(); }
   Overlay(); Replay(); Panel();
  }
void Step(const int delta)
  {
   int n=ArraySize(order),at=(delta>0 ? -1 : 0);
   for(int k=0;k<n;k++) if(order[k]==chosen) { at=k; break; }
   for(int k=1;k<=n;k++)
     {
      int i=order[(at+delta*k+2*n)%n]; if(Included(i)) { Pick(i); return; }
     }
   notice="No cases match the filter"; Panel();
  }
void FindCase()
  {
   query=ObjectGetString(0,P+"query",OBJPROP_TEXT); StringTrimLeft(query); StringTrimRight(query);
   int i=CaseIndex(query);
   if(i>=0 && loaded) { Pick(i); return; }
   string s=query; if(StringLen(s)==16) s+=":00";
   datetime t=ParseStamp(s); int matches=0,found=-1;
   for(int k=0;t>0 && k<ArraySize(order);k++)
     {
      i=order[k]; if(cases[i].signal!=t && cases[i].decision!=t) continue;
      found=i; matches++;
     }
   if(matches==1) { Pick(found); return; }
   notice=matches>1 ? "Multiple cases at this time; select by ID" : "ID or exact signal/decision time not found"; Panel();
  }
void CyclePair(const bool by_mode)
  {
   if(pair<0) return;
   string oldmode=Mode(),oldpolicy=Policy(); int n=ArraySize(pairs);
   for(int k=1;k<=n;k++)
     {
      int j=(pair+k)%n;
      if(by_mode && pairs[j].mode!=oldmode)
        {
         pair=j;
         for(int a=0;a<n;a++) if(pairs[a].mode==pairs[j].mode && pairs[a].policy==oldpolicy) { pair=a; break; }
         break;
        }
      if(!by_mode && pairs[j].mode==oldmode) { pair=j; break; }
     }
   metric_page=0; view="signal"; hidden_view=view;
  }
void ResetReview()
  {
   gate=0; status=0; excluded=false; all_lines=false; page=0; metric_page=0;
   current_symbol=true; direction_filter=0; date_from=""; date_to=""; from_time=0; to_time=0; pending_tries=0;
   query=""; notice=""; view="signal"; hidden_view=view;
   if(nav_changed) { ChartSetInteger(0,CHART_AUTOSCROLL,original_scroll); nav_changed=false; }
   Load(); Overlay(); Replay(); Panel();
  }
void Act(const string key)
  {
   notice="";
   if(key=="fold" || key=="expand") { compact=(key=="fold"); ObjectsDeleteAll(0,P); Overlay(); Panel(); return; }
   if(key=="reset" || key=="reload") { ResetReview(); return; }
   if(!loaded) { notice=bundle_error; Panel(); return; }
   if(key=="find") { FindCase(); return; }
   if(key=="prev" || key=="next") { Step(key=="prev" ? -1 : 1); return; }
   if(StringFind(key,"row")==0)
     {
      int k=(int)StringToInteger(StringSubstr(key,3)); if(k>=0 && k<PAGE && list_rows[k]>=0) Pick(list_rows[k]); return;
     }
   if(key=="jump") Navigate();
   else if(key=="m5") OpenSignalM5();
   else if(key=="open") { if(chosen>=0 && OpenReplay()) { view="signal"; hidden_view=view; Replay(true); } }
   else if(key=="signal" || key=="decision") { view=key; hidden_view=view; Replay(); }
   else if(key=="result")
     {
      if(view=="outcome") view=hidden_view; else { hidden_view=view; view="outcome"; }
      if(chosen<0) { view="signal"; notice="Select a case first"; }
      Replay();
     }
   else if(key=="mode" || key=="policy") { CyclePair(key=="mode"); Replay(); }
   else if(key=="gate" || key=="status" || key=="scope" || key=="direction" || key=="dates")
     {
      if(key=="gate") gate=(gate+1)%ArraySize(gates);
      else if(key=="status") { if(gate==0) gate=1; else status=(status+1)%ArraySize(statuses); }
      else if(key=="scope") current_symbol=!current_symbol;
      else if(key=="direction") direction_filter=(direction_filter+1)%ArraySize(directions);
      else
        {
         string a=ObjectGetString(0,P+"from",OBJPROP_TEXT),b=ObjectGetString(0,P+"to",OBJPROP_TEXT);
         datetime t1=ParseStamp(a+" 00:00:00"),t2=ParseStamp(b+" 23:59:59");
         if((a!="" && !t1) || (b!="" && !t2) || (t1 && t2 && t1>t2)) { notice="Use YYYY.MM.DD, start on or before end"; Panel(); return; }
         date_from=a; date_to=b; from_time=t1; to_time=t2;
        }
      page=0; excluded=false;
      if(chosen<0 || !Included(chosen)) FirstIncluded(); Pick(chosen,false); return;
     }
   else if(key=="lines") { all_lines=!all_lines; Overlay(); }
   else if(key=="list") { excluded=!excluded; page=0; }
   else if(key=="pageback") page--; else if(key=="pagefwd") page++;
   else if(key=="metricback") metric_page--; else if(key=="metricnext") metric_page++;
   else return;
   Panel();
  }
int OnInit()
  {
   Load(); Overlay(); Panel();
   if(!EventSetMillisecondTimer(300)) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnTimer()
  {
   PositionSignalM5();
   if(child<=0) return;
   if(!OwnChild()) { CloseReplay(); return; }
   // Events from the independent chart are not delivered to the host EA.
   // Button states are latched by MT5; poll only our small fixed set.
   for(int k=0;k<ArraySize(child_buttons);k++)
     {
      string key=child_buttons[k],name=P+"r."+key;
      if(ObjectGetInteger(child,name,OBJPROP_STATE)) { ObjectSetInteger(child,name,OBJPROP_STATE,false); Act(key); return; }
     }
   if(ChartGetInteger(child,CHART_WIDTH_IN_PIXELS)!=last_w || ChartGetInteger(child,CHART_HEIGHT_IN_PIXELS)!=last_h) Replay();
  }
void OnChartEvent(const int id,const long &lp,const double &dp,const string &name)
  {
   if(id==CHARTEVENT_OBJECT_ENDEDIT && name==P+"query") { FindCase(); return; }
   if(id!=CHARTEVENT_OBJECT_CLICK || StringFind(name,P)!=0) return;
   if(StringFind(name,O)==0)
     {
      int k=(int)StringToInteger(StringSubstr(name,StringLen(O))); if(loaded && k>=0 && k<ArraySize(levels)) Pick(levels[k].owner); return;
     }
   if(ObjectGetInteger(0,name,OBJPROP_TYPE)!=OBJ_BUTTON) return;
   ObjectSetInteger(0,name,OBJPROP_STATE,false); Act(StringSubstr(name,StringLen(P)));
  }
void OnDeinit(const int reason)
  {
   EventKillTimer(); CloseReplay(); ObjectsDeleteAll(0,P);
   if(nav_changed) ChartSetInteger(0,CHART_AUTOSCROLL,original_scroll);
   ChartRedraw(0);
  }
