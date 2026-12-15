#property strict
#property script_show_inputs
#include "../BTML1Contract.mqh"

input string InpExpectedGold="";
input string InpOutputTag="l1-probe-01";
input int InpSeconds=300;

string Field(string value)
{
   StringReplace(value,"\\","\\\\");
   StringReplace(value,"\t","\\t");
   StringReplace(value,"\r","\\r");
   StringReplace(value,"\n","\\n");
   return value;
}

bool Write(const int f,const string line)
{
   uchar bytes[];
   int n=StringToCharArray(line+"\n",bytes,0,WHOLE_ARRAY,CP_UTF8)-1;
   return n>0 && FileWriteArray(f,bytes,0,n)==(uint)n;
}

string ObjectState(const string name)
{
   long type=ObjectGetInteger(0,name,OBJPROP_TYPE);
   string state=EnumToString((ENUM_OBJECT)type)+"\t"+Field(ObjectGetString(0,name,OBJPROP_TEXT))+"\t"+
      (string)ObjectGetInteger(0,name,OBJPROP_CREATETIME);
   for(int anchor=0;anchor<2;anchor++)
   {
      long t=0;
      double p=0;
      bool has_time=ObjectGetInteger(0,name,OBJPROP_TIME,anchor,t);
      bool has_price=ObjectGetDouble(0,name,OBJPROP_PRICE,anchor,p);
      state+="\t"+(has_time ? (string)t : "")+"\t"+(has_price ? DoubleToString(p,_Digits) : "");
   }
   if(type==OBJ_ARROW) state+="\t"+(string)ObjectGetInteger(0,name,OBJPROP_ARROWCODE);
   else state+="\t";
   return state;
}

int FindName(const string &names[],const string name)
{
   for(int i=0;i<ArraySize(names);i++) if(names[i]==name) return i;
   return -1;
}

void OnStart()
{
   if(MQLInfoInteger(MQL_TESTER) || _Period!=PERIOD_M1 || !L1Token(InpExpectedGold) || _Symbol!=InpExpectedGold ||
      !L1Token(InpOutputTag) || InpSeconds<10 || InpSeconds>900)
   { Print("BTML1 probe: use a separate normal chart of the exact gold symbol, M1, 10-900 seconds"); return; }
   if(!TerminalInfoInteger(TERMINAL_CONNECTED) || ChartIndicatorsTotal(0,0)<1)
   { Print("BTML1 probe: connect the terminal and attach the verified first-option BTM to the chart"); return; }
   string path=L1_ROOT+"diagnostics\\"+InpOutputTag+".tsv";
   if(FileIsExist(path,FILE_COMMON)) { Print("BTML1 probe: choose a fresh InpOutputTag"); return; }
   int f=FileOpen(path,FILE_COMMON|FILE_WRITE|FILE_BIN|FILE_SHARE_READ);
   if(f==INVALID_HANDLE) { Print("BTML1 probe: could not open output, error ",GetLastError()); return; }
   bool ok=Write(f,"H\tBTML1-PROBE-1\tLIVE_DIAGNOSTIC_NOT_PILOT\t"+Field(AccountInfoString(ACCOUNT_SERVER))+"\t"+
      Field(_Symbol)+"\tM1\t"+(string)TerminalInfoInteger(TERMINAL_BUILD)+"\t"+(string)_Digits);
   for(int i=0;ok && i<ChartIndicatorsTotal(0,0);i++)
      ok=Write(f,"I\t"+Field(ChartIndicatorName(0,0,i)));
   string previous_names[], previous_states[], names[], states[];
   const ulong start=GetTickCount64();
   int polls=0,events=0;
   string last_quote="";
   bool have_baseline=false;
   while(ok && !IsStopped() && GetTickCount64()-start<(ulong)InpSeconds*1000)
   {
      if(_Symbol!=InpExpectedGold || _Period!=PERIOD_M1) { ok=false; break; }
      MqlTick before,after;
      bool have_before=SymbolInfoTick(_Symbol,before);
      int total=ObjectsTotal(0,-1,-1);
      if(total<0 || total>1500 || ArrayResize(names,total)!=total || ArrayResize(states,total)!=total)
      { ok=Write(f,"Q\tOBJECT_LIMIT_OR_READ_ERROR"); break; }
      bool consistent=true;
      for(int i=0;i<total && !IsStopped();i++)
      {
         names[i]=ObjectName(0,i,-1,-1);
         if(names[i]=="" || ObjectFind(0,names[i])<0) { consistent=false; break; }
         states[i]=ObjectState(names[i]);
      }
      if(IsStopped()) break;
      bool have_after=SymbolInfoTick(_Symbol,after);
      polls++;
      consistent=consistent && ObjectsTotal(0,-1,-1)==total;
      string quote=have_before ? (string)before.time_msc+"\t"+L1Price(before.bid,_Digits)+"\t"+L1Price(before.ask,_Digits) : "\t\t";
      string span=have_before && have_after && before.time_msc==after.time_msc && before.bid==after.bid && before.ask==after.ask ?
         "SAME_QUOTE_AT_POLL_EDGES" : "QUOTE_CHANGED_OR_UNAVAILABLE";
      bool wrote=false;
      if(!consistent)
         ok=Write(f,"Q\t"+(string)polls+"\tOBJECT_LIST_CHANGED_DURING_POLL");
      else
      {
         for(int i=0;i<total && ok;i++)
         {
            int k=FindName(previous_names,names[i]);
            if(k>=0 && states[i]==previous_states[k]) continue;
            if(!wrote) { ok=Write(f,"P\t"+(string)polls+"\t"+(string)(GetTickCount64()-start)+"\t"+quote+"\t"+span); wrote=true; }
            string kind=!have_baseline ? "BASELINE" : k<0 ? "ADDED" : "UPDATED";
            if(ok) ok=Write(f,"O\t"+(string)polls+"\t"+kind+"\t"+Field(names[i])+"\t"+states[i]);
            events++;
         }
         for(int i=0;i<ArraySize(previous_names) && ok;i++)
            if(FindName(names,previous_names[i])<0)
            {
               if(!wrote) { ok=Write(f,"P\t"+(string)polls+"\t"+(string)(GetTickCount64()-start)+"\t"+quote+"\t"+span); wrote=true; }
               if(ok) ok=Write(f,"O\t"+(string)polls+"\tREMOVED\t"+Field(previous_names[i]));
               events++;
            }
         if(ok && !wrote && quote!=last_quote)
            ok=Write(f,"P\t"+(string)polls+"\t"+(string)(GetTickCount64()-start)+"\t"+quote+"\t"+span);
         last_quote=quote;
         ArrayCopy(previous_names,names); ArrayResize(previous_names,total);
         ArrayCopy(previous_states,states); ArrayResize(previous_states,total);
         have_baseline=true;
      }
      if(polls%10==0) FileFlush(f);
      Sleep(250);
   }
   if(ok) ok=Write(f,"Z\t"+(string)polls+"\t"+(string)events);
   FileFlush(f);
   FileClose(f);
   Print("BTML1 probe ",ok ? "saved: " : "partial: ",TerminalInfoString(TERMINAL_COMMONDATA_PATH),"\\Files\\",path);
}
