//+------------------------------------------------------------------+
//| DataExporter.mq5 - export OHLC + spread (M1/M5/M15), optional    |
//| ticks and symbol specs to MQL5/Files/<subdir>/                   |
//| Times are broker SERVER time, format "yyyy.mm.dd hh:mi".         |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string   InpSymbols   = "";                  // Comma separated; empty = Market Watch
input datetime InpFrom      = D'2026.10.01 00:00';
input datetime InpTo        = D'2026.12.31 00:00';
input bool     InpM1        = true;
input bool     InpM5        = true;
input bool     InpM15       = true;
input bool     InpTicks     = false;               // large files
input string   InpSubdir    = "btm";
input int      InpSyncWaitS = 30;                  // max seconds to wait for history sync per series

//+------------------------------------------------------------------+
int CollectSymbols(string &out[])
  {
   ArrayResize(out,0);
   if(StringLen(InpSymbols)>0)
     {
      string parts[];
      int n=StringSplit(InpSymbols,',',parts);
      for(int i=0;i<n;i++)
        {
         string s=parts[i];
         StringTrimLeft(s); StringTrimRight(s);
         if(s=="") continue;
         SymbolSelect(s,true);
         int k=ArraySize(out); ArrayResize(out,k+1); out[k]=s;
        }
      return ArraySize(out);
     }
   int total=SymbolsTotal(true);
   ArrayResize(out,total);
   for(int i=0;i<total;i++) out[i]=SymbolName(i,true);
   return total;
  }

//+------------------------------------------------------------------+
string TfName(ENUM_TIMEFRAMES tf)
  {
   if(tf==PERIOD_M1)  return "M1";
   if(tf==PERIOD_M5)  return "M5";
   if(tf==PERIOD_M15) return "M15";
   return EnumToString(tf);
  }

//+------------------------------------------------------------------+
int CopyRatesSynced(string sym,ENUM_TIMEFRAMES tf,MqlRates &rates[])
  {
   int got=-1;
   uint start=GetTickCount();
   while(!IsStopped())
     {
      ResetLastError();
      got=CopyRates(sym,tf,InpFrom,InpTo,rates);
      bool synced=(bool)SeriesInfoInteger(sym,tf,SERIES_SYNCHRONIZED);
      if(got>0 && synced) break;
      if(GetTickCount()-start>(uint)InpSyncWaitS*1000) break;
      Sleep(500);
     }
   return got;
  }

//+------------------------------------------------------------------+
bool ExportRates(string sym,ENUM_TIMEFRAMES tf)
  {
   MqlRates rates[];
   ArraySetAsSeries(rates,false);
   int n=CopyRatesSynced(sym,tf,rates);
   if(n<=0)
     {
      PrintFormat("DataExporter: %s %s no data (err %d)",sym,TfName(tf),GetLastError());
      return false;
     }
   string fn=InpSubdir+"\\"+sym+"_"+TfName(tf)+".csv";
   int h=FileOpen(fn,FILE_WRITE|FILE_CSV|FILE_ANSI,',');
   if(h==INVALID_HANDLE) { PrintFormat("cannot open %s err %d",fn,GetLastError()); return false; }
   FileWrite(h,"time","open","high","low","close","tick_volume","spread","real_volume");
   int digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   for(int i=0;i<n;i++)
      FileWrite(h,TimeToString(rates[i].time,TIME_DATE|TIME_MINUTES),
                DoubleToString(rates[i].open,digits),DoubleToString(rates[i].high,digits),
                DoubleToString(rates[i].low,digits),DoubleToString(rates[i].close,digits),
                (string)rates[i].tick_volume,(string)rates[i].spread,(string)rates[i].real_volume);
   FileClose(h);
   PrintFormat("DataExporter: %s %s %d bars [%s .. %s]",sym,TfName(tf),n,
               TimeToString(rates[0].time),TimeToString(rates[n-1].time));
   return true;
  }

//+------------------------------------------------------------------+
void ExportTicks(string sym)
  {
   string fn=InpSubdir+"\\"+sym+"_ticks.csv";
   int h=FileOpen(fn,FILE_WRITE|FILE_CSV|FILE_ANSI,',');
   if(h==INVALID_HANDLE) return;
   FileWrite(h,"time_msc","bid","ask","flags");
   int digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   // one day per chunk to keep memory bounded
   for(datetime d=InpFrom; d<InpTo && !IsStopped(); d+=86400)
     {
      MqlTick ticks[];
      ulong from_msc=(ulong)d*1000, to_msc=(ulong)MathMin((long)(d+86400),(long)InpTo)*1000-1;
      int n=CopyTicksRange(sym,ticks,COPY_TICKS_ALL,from_msc,to_msc);
      for(int i=0;i<n;i++)
         FileWrite(h,(string)ticks[i].time_msc,DoubleToString(ticks[i].bid,digits),
                   DoubleToString(ticks[i].ask,digits),(string)ticks[i].flags);
     }
   FileClose(h);
  }

//+------------------------------------------------------------------+
void ExportSymbolSpecs(string &syms[])
  {
   int h=FileOpen(InpSubdir+"\\symbols_info.csv",FILE_WRITE|FILE_CSV|FILE_ANSI,',');
   if(h==INVALID_HANDLE) return;
   FileWrite(h,"symbol","digits","point","tick_size","tick_value","contract_size",
             "currency_base","currency_profit","path","server_time_export","gmt_offset_s");
   long gmt_off=(long)(TimeTradeServer()-TimeGMT());
   for(int i=0;i<ArraySize(syms);i++)
     {
      string s=syms[i];
      FileWrite(h,s,(string)SymbolInfoInteger(s,SYMBOL_DIGITS),
                DoubleToString(SymbolInfoDouble(s,SYMBOL_POINT),10),
                DoubleToString(SymbolInfoDouble(s,SYMBOL_TRADE_TICK_SIZE),10),
                DoubleToString(SymbolInfoDouble(s,SYMBOL_TRADE_TICK_VALUE),10),
                DoubleToString(SymbolInfoDouble(s,SYMBOL_TRADE_CONTRACT_SIZE),4),
                SymbolInfoString(s,SYMBOL_CURRENCY_BASE),SymbolInfoString(s,SYMBOL_CURRENCY_PROFIT),
                SymbolInfoString(s,SYMBOL_PATH),TimeToString(TimeTradeServer(),TIME_DATE|TIME_SECONDS),
                (string)gmt_off);
     }
   FileClose(h);
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   string syms[];
   int n=CollectSymbols(syms);
   PrintFormat("DataExporter: %d symbols, %s .. %s",n,TimeToString(InpFrom),TimeToString(InpTo));
   ExportSymbolSpecs(syms);
   for(int i=0;i<n && !IsStopped();i++)
     {
      if(InpM1)  ExportRates(syms[i],PERIOD_M1);
      if(InpM5)  ExportRates(syms[i],PERIOD_M5);
      if(InpM15) ExportRates(syms[i],PERIOD_M15);
      if(InpTicks) ExportTicks(syms[i]);
     }
   Print("DataExporter: done. Files in MQL5\\Files\\",InpSubdir);
  }
//+------------------------------------------------------------------+
