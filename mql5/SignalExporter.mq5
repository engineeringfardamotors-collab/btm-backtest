//+------------------------------------------------------------------+
//| SignalExporter.mq5                                               |
//| BTM_PRO is a compiled .ex5 without source, so this script makes  |
//| no assumption about its object names or buffers. It dumps:       |
//|  1) every chart object (all open charts, or the current one)     |
//|     -> objects_<symbol>_<tf>.csv                                  |
//|  2) every buffer of every indicator whose name contains          |
//|     InpIndicatorMatch -> buffers_<symbol>_<tf>.csv                |
//| The Python side (btm/signals/loader.py) maps objects/buffers to  |
//| signals using patterns configured in default.yaml.               |
//|                                                                  |
//| Usage: set BTM input L4HistoryBars / l2_history_bars high enough |
//| for the period you want, let the chart load, then run this.      |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input bool   InpAllCharts       = true;     // dump every open chart
input string InpIndicatorMatch  = "BTM";    // substring of indicator short name
input int    InpBufferBars      = 5000;     // bars of buffer history to dump
input int    InpMaxBuffers      = 32;
input string InpSubdir          = "btm";

//+------------------------------------------------------------------+
string Tf(ENUM_TIMEFRAMES tf) { string s=EnumToString(tf); StringReplace(s,"PERIOD_",""); return s; }
string Esc(string s) { StringReplace(s,"\"","'"); StringReplace(s,"\n"," "); StringReplace(s,"\r"," "); return "\""+s+"\""; }
string T(datetime t) { return t==0 ? "" : TimeToString(t,TIME_DATE|TIME_SECONDS); }

//+------------------------------------------------------------------+
void DumpObjects(long cid)
  {
   string sym=ChartSymbol(cid);
   ENUM_TIMEFRAMES tf=(ENUM_TIMEFRAMES)ChartPeriod(cid);
   int digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   string fn=InpSubdir+"\\objects_"+sym+"_"+Tf(tf)+".csv";
   int h=FileOpen(fn,FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) { Print("cannot open ",fn," ",GetLastError()); return; }
   FileWriteString(h,"symbol,tf,subwindow,name,type,time1,price1,time2,price2,time3,price3,color,arrow_code,anchor,text,tooltip,ray_right,create_time\n");
   int windows=(int)ChartGetInteger(cid,CHART_WINDOWS_TOTAL);
   int count=0;
   for(int w=0; w<windows; w++)
     {
      int total=ObjectsTotal(cid,w,-1);
      for(int i=0;i<total;i++)
        {
         string name=ObjectName(cid,i,w,-1);
         ENUM_OBJECT type=(ENUM_OBJECT)ObjectGetInteger(cid,name,OBJPROP_TYPE);
         datetime t[3]={0,0,0}; double p[3]={0,0,0};
         for(int k=0;k<3;k++)
           {
            t[k]=(datetime)ObjectGetInteger(cid,name,OBJPROP_TIME,k);
            p[k]=ObjectGetDouble(cid,name,OBJPROP_PRICE,k);
           }
         string line=StringFormat("%s,%s,%d,%s,%s,%s,%s,%s,%s,%s,%s,%d,%d,%d,%s,%s,%d,%s\n",
                                  sym,Tf(tf),w,Esc(name),EnumToString(type),
                                  T(t[0]),DoubleToString(p[0],digits),T(t[1]),DoubleToString(p[1],digits),
                                  T(t[2]),DoubleToString(p[2],digits),
                                  (int)ObjectGetInteger(cid,name,OBJPROP_COLOR),
                                  (int)ObjectGetInteger(cid,name,OBJPROP_ARROWCODE),
                                  (int)ObjectGetInteger(cid,name,OBJPROP_ANCHOR),
                                  Esc(ObjectGetString(cid,name,OBJPROP_TEXT)),
                                  Esc(ObjectGetString(cid,name,OBJPROP_TOOLTIP)),
                                  (int)ObjectGetInteger(cid,name,OBJPROP_RAY_RIGHT),
                                  T((datetime)ObjectGetInteger(cid,name,OBJPROP_CREATETIME)));
         FileWriteString(h,line);
         count++;
        }
     }
   FileClose(h);
   PrintFormat("SignalExporter: %s %s objects=%d -> %s",sym,Tf(tf),count,fn);
  }

//+------------------------------------------------------------------+
void DumpBuffers(long cid)
  {
   string sym=ChartSymbol(cid);
   ENUM_TIMEFRAMES tf=(ENUM_TIMEFRAMES)ChartPeriod(cid);
   int windows=(int)ChartGetInteger(cid,CHART_WINDOWS_TOTAL);
   for(int w=0; w<windows; w++)
     {
      int ni=ChartIndicatorsTotal(cid,w);
      for(int j=0;j<ni;j++)
        {
         string iname=ChartIndicatorName(cid,w,j);
         if(StringFind(iname,InpIndicatorMatch)<0) continue;
         int handle=ChartIndicatorGet(cid,w,iname);
         if(handle==INVALID_HANDLE) continue;
         // find how many buffers respond
         int nb=0;
         double probe[];
         for(int b=0;b<InpMaxBuffers;b++)
           {
            ResetLastError();
            if(CopyBuffer(handle,b,0,1,probe)<=0) break;
            nb++;
           }
         datetime times[];
         int nbars=CopyTime(sym,tf,0,InpBufferBars,times);
         string fn=InpSubdir+"\\buffers_"+sym+"_"+Tf(tf)+".csv";
         int h=FileOpen(fn,FILE_WRITE|FILE_TXT|FILE_ANSI);
         if(h==INVALID_HANDLE || nbars<=0) { IndicatorRelease(handle); continue; }
         string hdr="time";
         for(int b=0;b<nb;b++) hdr+=",b"+(string)b;
         FileWriteString(h,"# indicator="+iname+"\n"+hdr+"\n");
         double data[];
         ArrayResize(data,nb*nbars);
         ArrayInitialize(data,EMPTY_VALUE);
         for(int b=0;b<nb;b++)
           {
            double tmp[];
            ArraySetAsSeries(tmp,false);
            int got=CopyBuffer(handle,b,0,nbars,tmp);
            int off=nbars-got;
            for(int k=0;k<got;k++) data[b*nbars+off+k]=tmp[k];
           }
         int digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
         for(int k=0;k<nbars;k++)
           {
            string line=T(times[k]);
            for(int b=0;b<nb;b++)
              {
               double v=data[b*nbars+k];
               line+=","+((v==EMPTY_VALUE || !MathIsValidNumber(v)) ? "" : DoubleToString(v,digits+2));
              }
            FileWriteString(h,line+"\n");
           }
         FileClose(h);
         IndicatorRelease(handle);
         PrintFormat("SignalExporter: %s %s indicator '%s' buffers=%d bars=%d -> %s",sym,Tf(tf),iname,nb,nbars,fn);
        }
     }
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   if(!InpAllCharts) { DumpObjects(ChartID()); DumpBuffers(ChartID()); return; }
   for(long cid=ChartFirst(); cid>=0; cid=ChartNext(cid))
     {
      DumpObjects(cid);
      DumpBuffers(cid);
     }
   Print("SignalExporter: done");
  }
//+------------------------------------------------------------------+
