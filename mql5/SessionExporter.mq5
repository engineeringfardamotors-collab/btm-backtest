//+------------------------------------------------------------------+
//| SessionExporter.mq5 - trade/quote sessions per symbol -> CSV      |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string InpSymbols = "";      // Comma separated; empty = Market Watch
input string InpSubdir  = "btm";

string Hhmm(datetime secs_from_midnight)
  {
   long s=(long)secs_from_midnight;
   return StringFormat("%02d:%02d",(int)(s/3600),(int)((s%3600)/60));
  }

void OnStart()
  {
   string syms[];
   if(StringLen(InpSymbols)>0) StringSplit(InpSymbols,',',syms);
   else
     {
      int t=SymbolsTotal(true); ArrayResize(syms,t);
      for(int i=0;i<t;i++) syms[i]=SymbolName(i,true);
     }
   int h=FileOpen(InpSubdir+"\\sessions.csv",FILE_WRITE|FILE_CSV|FILE_ANSI,',');
   if(h==INVALID_HANDLE) { Print("cannot open sessions.csv ",GetLastError()); return; }
   FileWrite(h,"symbol","kind","day_of_week","index","from","to");
   for(int i=0;i<ArraySize(syms);i++)
     {
      string s=syms[i]; StringTrimLeft(s); StringTrimRight(s);
      if(s=="") continue;
      for(int d=0; d<7; d++)
         for(int k=0; k<10; k++)
           {
            datetime f,t;
            if(SymbolInfoSessionTrade(s,(ENUM_DAY_OF_WEEK)d,k,f,t))
               FileWrite(h,s,"trade",d,k,Hhmm(f),Hhmm(t));
            if(SymbolInfoSessionQuote(s,(ENUM_DAY_OF_WEEK)d,k,f,t))
               FileWrite(h,s,"quote",d,k,Hhmm(f),Hhmm(t));
           }
     }
   FileClose(h);
   Print("SessionExporter: done");
  }
