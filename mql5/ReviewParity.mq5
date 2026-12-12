// Run as an MT5 script in a disposable terminal. Copy both original M5 CSVs to
// Common/Files/btm/parity. Read native.csv in that same folder after completion.
// Each observed M5 bar is inserted as one M1 record at its own open. MT5's
// M5 aggregation then preserves that bar's complete OHLC without interpolation.
#property strict
#property script_show_inputs
input string InpParityFolder="btm\\parity";

bool NativeValues(const string sym,const string source,const datetime cutoff,const int digits,const int output)
  {
   int h=FileOpen(InpParityFolder+"\\"+source+"_M5.csv",FILE_BIN|FILE_READ|FILE_COMMON);
   if(h==INVALID_HANDLE) { Print("Missing source ",source); return false; }
   uchar data[]; int size=(int)FileSize(h); uint read=FileReadArray(h,data); FileClose(h);
   if(size<=0 || read!=size) return false;
   string lines[]; int count=StringSplit(CharArrayToString(data,0,size,CP_UTF8),'\n',lines); ArrayFree(data);
   MqlRates rates[]; int n=0;
   for(int i=1;i<count;i++)
     {
      string cells[]; if(StringLen(lines[i])<2) continue;
      if(StringSplit(lines[i],',',cells)!=8) { Print("Invalid OHLC record ",i); return false; }
      datetime t=StringToTime(cells[0]); if(t>cutoff) break;
      if(t==0 || (n>0 && rates[n-1].time>=t)) { Print("Invalid bar order ",i); return false; }
      ArrayResize(rates,n+1,512); rates[n].time=t;
      rates[n].open=StringToDouble(cells[1]); rates[n].high=StringToDouble(cells[2]);
      rates[n].low=StringToDouble(cells[3]); rates[n].close=StringToDouble(cells[4]);
      rates[n].tick_volume=StringToInteger(cells[5]); rates[n].spread=(int)StringToInteger(cells[6]); rates[n].real_volume=StringToInteger(cells[7]); n++;
     }
   if(n<78 || rates[n-1].time!=cutoff) { Print("Missing cutoff or insufficient history ",source); return false; }
   if(!CustomSymbolSetInteger(sym,SYMBOL_DIGITS,digits) || !SymbolSelect(sym,true) || CustomRatesUpdate(sym,rates)!=n)
     { Print("Cannot initialize scratch history ",GetLastError()); return false; }
   int handle=iIchimoku(sym,PERIOD_M5,9,26,52);
   if(handle==INVALID_HANDLE) return false;
   string fields[]={"tenkan","kijun","span_a_cur","span_b_cur","span_a_raw","span_b_raw"};
   int buffers[]={0,1,2,3,2,3}, offsets[]={0,0,0,0,-26,-26};
   double values[6],buf[1]; bool ready=false;
   for(int attempt=0;attempt<100 && !IsStopped();attempt++)
     {
      int shift=iBarShift(sym,PERIOD_M5,cutoff,true);
      if(shift==0 && Bars(sym,PERIOD_M5)==n)
        {
         ready=true;
         for(int k=0;k<6;k++)
           {
            if(CopyBuffer(handle,buffers[k],shift+offsets[k],1,buf)!=1 || buf[0]==EMPTY_VALUE || !MathIsValidNumber(buf[0])) { ready=false; break; }
            values[k]=buf[0];
           }
         if(ready && BarsCalculated(handle)>=n) break;
         ready=false;
        }
      Sleep(100);
     }
   IndicatorRelease(handle);
   if(!ready) { Print("Native buffers unavailable ",source," bars=",Bars(sym,PERIOD_M5)," expected=",n," err=",GetLastError()); return false; }
   for(int k=0;k<6;k++) FileWrite(output,source,"M5",TimeToString(cutoff,TIME_DATE|TIME_MINUTES),fields[k],buffers[k],offsets[k],DoubleToString(values[k],12),n,TerminalInfoInteger(TERMINAL_BUILD));
   return true;
  }
void OnStart()
  {
   string sources[]={"US100.st","USDJPY.st"}; datetime cutoffs[]={D'2026.12.11 10:55',D'2026.12.11 05:25'};
   int digits[]={2,3};
   string out=InpParityFolder+"\\native.csv";
   int output=FileOpen(out,FILE_WRITE|FILE_CSV|FILE_ANSI|FILE_COMMON,',',CP_UTF8);
   if(output==INVALID_HANDLE) { Print("Cannot create ",out); return; }
   FileWrite(output,"symbol","tf","time","field","buffer","offset","native","input_bars","build");
   bool ok=true;
   for(int i=0;i<2 && ok;i++)
     {
      string sym=StringFormat("BTMP_%X_%X_%d",(uint)ChartID(),(uint)GetMicrosecondCount(),i);
      if(!CustomSymbolCreate(sym,"BTMParity")) { ok=false; break; }
      ok=NativeValues(sym,sources[i],cutoffs[i],digits[i],output);
      SymbolSelect(sym,false); CustomSymbolDelete(sym);
     }
   FileClose(output);
   if(!ok) FileDelete(out,FILE_COMMON);
   Print("ReviewParity ",ok ? "PASS " : "FAILED ",out);
  }
