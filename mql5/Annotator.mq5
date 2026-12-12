//+------------------------------------------------------------------+
//| Annotator.mq5                                                    |
//| Draw entry/SL/TP levels plus A1 / B5 / TK markers for one signal  |
//| on the current chart and save a standardized screenshot.          |
//|                                                                  |
//| Reads signals_export.csv (written by the Python pipeline) with     |
//| columns: id,symbol,direction,signal_time,entry,sl,tp1..tpN        |
//| and optionally ev_A1_time, ev_B5_time, ev_TK_time (server time).   |
//| One row per signal; the script picks the row for _Symbol (and     |
//| optionally InpSignalId) and shoots it.                            |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string InpCsv        = "btm\\signals_export.csv";  // under MQL5\Files
input string InpSignalId   = "";        // empty = latest row for this symbol
input string InpSubdir     = "btm\\shots";
input int    InpBarsBack   = 60;        // bars shown after the signal
input int    InpBarsBefore = 160;       // bars kept before it
input int    InpWidthPx    = 1600;
input int    InpHeightPx   = 900;
input bool   InpDrawEvents = true;

//+------------------------------------------------------------------+
void CleanObjects()
  {
   for(int i=ObjectsTotal(0,-1,-1)-1;i>=0;i--)
     {
      string nm=ObjectName(0,i,-1,-1);
      if(StringFind(nm,"ann_")==0) ObjectDelete(0,nm);
     }
  }

//+------------------------------------------------------------------+
void HLine(const string name,double price,color col,ENUM_LINE_STYLE st,int width)
  {
   if(ObjectFind(0,name)>=0) ObjectDelete(0,name);
   ObjectCreate(0,name,OBJ_HLINE,0,0,price);
   ObjectSetInteger(0,name,OBJPROP_COLOR,col);
   ObjectSetInteger(0,name,OBJPROP_STYLE,st);
   ObjectSetInteger(0,name,OBJPROP_WIDTH,width);
  }

//+------------------------------------------------------------------+
void Marker(datetime t,double price,const string text,color col,int code)
  {
   string nm="ann_ev_"+text+"_"+(string)(long)t;
   if(ObjectFind(0,nm)>=0) ObjectDelete(0,nm);
   ObjectCreate(0,nm,OBJ_ARROW,0,t,price);
   ObjectSetInteger(0,nm,OBJPROP_ARROWCODE,code);
   ObjectSetInteger(0,nm,OBJPROP_COLOR,col);
   ObjectSetInteger(0,nm,OBJPROP_WIDTH,2);
   string tn=nm+"_t";
   if(ObjectFind(0,tn)>=0) ObjectDelete(0,tn);
   ObjectCreate(0,tn,OBJ_TEXT,0,t,price);
   ObjectSetString(0,tn,OBJPROP_TEXT,text);
   ObjectSetInteger(0,tn,OBJPROP_COLOR,col);
   ObjectSetInteger(0,tn,OBJPROP_ANCHOR,ANCHOR_LOWER);
  }

//+------------------------------------------------------------------+
bool SplitCsv(const string line,string &out[])
  {
   string tmp=line;
   StringTrimRight(tmp);
   return (StringSplit(tmp,',',out)>0);
  }

//+------------------------------------------------------------------+
int ColIndex(string &hdr[],const string name)
  {
   for(int i=0;i<ArraySize(hdr);i++) if(hdr[i]==name) return i;
   return -1;
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   int h=FileOpen(InpCsv,FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE)
     {
      PrintFormat("Annotator: cannot open %s (err %d). Copy signals_export.csv into MQL5\\Files\\btm\\",InpCsv,GetLastError());
      return;
     }

   string hdr[], cells[];
   if(!SplitCsv(FileReadString(h),hdr)) { FileClose(h); return; }
   int cId=ColIndex(hdr,"id"), cSym=ColIndex(hdr,"symbol"), cDir=ColIndex(hdr,"direction");
   int cTime=ColIndex(hdr,"signal_time"), cEp=ColIndex(hdr,"entry"), cSl=ColIndex(hdr,"sl");
   int cA1=ColIndex(hdr,"ev_A1_time"), cB5=ColIndex(hdr,"ev_B5_time"), cTK=ColIndex(hdr,"ev_TK_time");

   string best[];   // chosen row
   ArrayResize(best,0);
   while(!FileIsEnding(h))
     {
      string line=FileReadString(h);
      if(StringLen(line)<3) continue;
      if(!SplitCsv(line,cells)) continue;
      if(cSym<0 || cSym>=ArraySize(cells)) continue;
      if(cells[cSym]!=_Symbol) continue;
      if(StringLen(InpSignalId)>0 && cId>=0 && cells[cId]!=InpSignalId) continue;
      ArrayCopy(best,cells);          // last match wins (= latest row for the symbol)
     }
   FileClose(h);
   if(ArraySize(best)==0)
     {
      PrintFormat("Annotator: no row for %s (id='%s')",_Symbol,InpSignalId);
      return;
     }

   datetime st=StringToTime(best[cTime]);
   double ep=StringToDouble(best[cEp]), sl=StringToDouble(best[cSl]);
   if(st==0 || ep<=0 || sl<=0) { Print("Annotator: bad row (time/entry/sl)"); return; }

   // frame the signal
   ChartSetInteger(0,CHART_AUTOSCROLL,false);
   ChartSetInteger(0,CHART_SHIFT,false);
   ChartNavigate(0,CHART_CURRENT_POS,-InpBarsBack);
   ChartRedraw();

   CleanObjects();
   HLine("ann_ep",ep,(color)32768,STYLE_SOLID,3);
   HLine("ann_sl",sl,(color)255,STYLE_SOLID,3);
   for(int k=1;k<=20;k++)
     {
      string key="tp"+(string)k;
      int ci=ColIndex(hdr,key);
      if(ci<0 || ci>=ArraySize(best) || StringLen(best[ci])==0) break;
      double tp=StringToDouble(best[ci]);
      if(tp<=0) break;
      HLine("ann_tp"+(string)k,tp,(color)16711680,STYLE_DOT,1);
     }

   if(InpDrawEvents)
     {
      // Marker prices are deliberately neutral: the exact bar price at the event is
      // unknown here, so markers sit a fixed distance off the level they refer to.
      double off=10*_Point;
      if(cA1>=0 && cA1<ArraySize(best) && StringLen(best[cA1])>0)
         Marker(StringToTime(best[cA1]),sl-off,"A1",(color)9109504,225);
      if(cB5>=0 && cB5<ArraySize(best) && StringLen(best[cB5])>0)
         Marker(StringToTime(best[cB5]),ep+off,"B5",(color)255,226);
      if(cTK>=0 && cTK<ArraySize(best) && StringLen(best[cTK])>0)
         Marker(StringToTime(best[cTK]),ep+2*off,"TK",(color)8421504,227);
     }

   string dir=(cDir>=0 && cDir<ArraySize(best))?best[cDir]:"?";
   string vline="ann_signal";
   if(ObjectFind(0,vline)>=0) ObjectDelete(0,vline);
   ObjectCreate(0,vline,OBJ_VLINE,0,st,0);
   ObjectSetInteger(0,vline,OBJPROP_COLOR,clrBlack);
   ObjectSetInteger(0,vline,OBJPROP_STYLE,STYLE_DASHDOT);

   ChartRedraw();
   Sleep(400);

   string fn=InpSubdir+"\\"+(cId>=0?best[cId]:_Symbol)+"_"+
             TimeToString(st,TIME_DATE|TIME_MINUTES)+".png";
   StringReplace(fn," ","-");
   StringReplace(fn,":","");
   if(!ChartScreenShot(0,fn,InpWidthPx,InpHeightPx,ALIGN_RIGHT))
      PrintFormat("Annotator: ChartScreenShot failed err %d",GetLastError());
   else
      PrintFormat("Annotator: saved %s  (%s %s entry=%.*f sl=%.*f)",fn,_Symbol,dir,_Digits,ep,_Digits,sl);
  }
//+------------------------------------------------------------------+
