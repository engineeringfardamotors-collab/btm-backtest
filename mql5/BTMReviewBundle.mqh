// Published, read-only review bundle in the terminal Common/Files sandbox.
struct ReviewCase
  {
   string id,symbol,tf,direction,score,core,base,plus_m15,mtf,summary;
   datetime signal,decision;
  };
struct ReviewLevel
  {
   int owner;
   string role;
   datetime start,end;
   double price;
   color ink;
   int style,width;
  };
struct ReviewScreen { int owner; string view,mode,policy,file; };
struct ReviewPair   { string mode,policy,metrics; };
ReviewCase cases[];
ReviewLevel levels[];
ReviewScreen screens[];
ReviewPair pairs[];
string bundle_root,bundle_error;

bool RelativePath(string value,bool single=false)
  {
   StringReplace(value,"/","\\");
   string parts[];
   int n=StringSplit(value,'\\',parts);
   if(n<1 || (single && n!=1) || StringFind(value,":")>=0) return false;
   for(int i=0;i<n;i++)
     {
      string part=parts[i];
      int len=StringLen(part);
      if(len==0 || StringSubstr(part,len-1)=="." || StringSubstr(part,len-1)==" ") return false;
      for(int j=0;j<len;j++)
        {
         ushort ch=StringGetCharacter(part,j);
         if(ch<32 || StringFind("<>\"|?*",ShortToString(ch))>=0) return false;
        }
     }
   return true;
  }
int CaseIndex(const string id)
  {
   for(int i=0;i<ArraySize(cases);i++) if(cases[i].id==id) return i;
   return -1;
  }
int PairIndex(const string mode,const string policy)
  {
   for(int i=0;i<ArraySize(pairs);i++) if(pairs[i].mode==mode && pairs[i].policy==policy) return i;
   int i=ArraySize(pairs);
   ArrayResize(pairs,i+1,32);
   pairs[i].mode=mode; pairs[i].policy=policy; pairs[i].metrics="";
   return i;
  }
// Use binary reads so LF, CRLF, UTF-8 BOM, quoted tabs/newlines and final empty
// fields are all independent of MetaTrader's text-mode line-ending handling.
bool NextRow(const string &text,int &pos,string &row[],string &error)
  {
   int n=StringLen(text),field=0,start=pos;
   bool quoted=false,closed=false;
   ArrayResize(row,1); row[0]="";
   while(pos<n)
     {
      ushort ch=StringGetCharacter(text,pos);
      if(ch=='"')
        {
         if(quoted)
           {
            if(pos>start) row[field]+=StringSubstr(text,start,pos-start);
            pos++;
            if(pos<n && StringGetCharacter(text,pos)=='"') { row[field]+="\""; pos++; }
            else { quoted=false; closed=true; }
            start=pos; continue;
           }
         if(closed || pos!=start) { error="unexpected quote"; return false; }
         quoted=true; start=++pos; continue;
        }
      if(!quoted && (ch=='\t' || ch=='\r' || ch=='\n'))
        {
         if(pos>start) row[field]+=StringSubstr(text,start,pos-start);
         pos++;
         if(ch!='\t')
           {
            if(ch=='\r' && pos<n && StringGetCharacter(text,pos)=='\n') pos++;
            return true;
           }
         field++; ArrayResize(row,field+1); row[field]=""; start=pos; closed=false; continue;
        }
      if(closed) { error="text after closing quote"; return false; }
      pos++;
     }
   if(quoted) { error="unterminated quote"; return false; }
   if(pos>start) row[field]+=StringSubstr(text,start,pos-start);
   return true;
  }
datetime ParseStamp(const string value)
  {
   if(StringLen(value)!=19) return 0;
   datetime t=StringToTime(value);
   return TimeToString(t,TIME_DATE|TIME_SECONDS)==value ? t : 0;
  }
color LevelInk(const string s)
  {
   if(StringLen(s)==7 && StringGetCharacter(s,0)=='#')
     {
      string digits="0123456789ABCDEF",value=s;
      StringToUpper(value); uint rgb=0;
      for(int i=1;i<=6;i++)
        {
         int d=StringFind(digits,StringSubstr(value,i,1));
         if(d<0) return clrSilver;
         rgb=(rgb<<4)+(uint)d;
        }
      return (color)(((rgb&255)<<16)|(rgb&0xff00)|(rgb>>16));
     }
   return s=="" ? clrSilver : (color)StringToInteger(s);
  }
int LevelStyle(string s)
  {
   StringToUpper(s); StringReplace(s,"STYLE_","");
   string styles[]={"SOLID","DASH","DOT","DASHDOT","DASHDOTDOT"};
   for(int i=0;i<5;i++) if(s==styles[i]) return i;
   return (int)MathMax(0,MathMin(4,StringToInteger(s)));
  }
bool AddRow(const int table,string &v[],string &error)
  {
   if(table==0)
     {
      int i=ArraySize(cases);
      if(v[0]=="" || v[1]=="" || v[2]=="" || CaseIndex(v[0])>=0) { error="missing key or duplicate case"; return false; }
      ArrayResize(cases,i+1,128);
      cases[i].id=v[0]; cases[i].symbol=v[1]; cases[i].tf=v[2]; cases[i].direction=v[3]; cases[i].score=v[4];
      cases[i].signal=ParseStamp(v[5]); cases[i].decision=ParseStamp(v[6]);
      if(!cases[i].signal || (v[6]!="" && !cases[i].decision)) { error="invalid MT5 time"; return false; }
      cases[i].core=v[7]; cases[i].base=v[8]; cases[i].plus_m15=v[9]; cases[i].mtf=v[10]; cases[i].summary=v[11];
     }
   else if(table==3)
     {
      int p=PairIndex(v[0],v[1]);
      if(pairs[p].metrics!="") pairs[p].metrics+="\n";
      pairs[p].metrics+=v[2];
     }
   else
     {
      int owner=CaseIndex(v[0]);
      if(owner<0) { error="unknown case "+v[0]; return false; }
      if(table==1)
        {
         int i=ArraySize(levels); ArrayResize(levels,i+1,256);
         levels[i].owner=owner; levels[i].role=v[1]; levels[i].price=StringToDouble(v[2]);
         levels[i].start=ParseStamp(v[3]); levels[i].end=ParseStamp(v[4]);
         if(!levels[i].start || (v[4]!="" && !levels[i].end) || v[2]=="") { error="invalid level anchor"; return false; }
         levels[i].ink=LevelInk(v[5]); levels[i].style=LevelStyle(v[6]); levels[i].width=(int)MathMax(1,MathMin(5,StringToInteger(v[7])));
        }
      else
        {
         bool outcome=v[1]=="outcome";
         if((!outcome && v[1]!="signal" && v[1]!="decision") || !RelativePath(v[4]) ||
            (outcome && (v[2]=="" || v[3]=="")) || (!outcome && (v[2]!="" || v[3]!=""))) { error="invalid screen key/path"; return false; }
         int i=ArraySize(screens); ArrayResize(screens,i+1,256);
         screens[i].owner=owner; screens[i].view=v[1]; screens[i].mode=v[2]; screens[i].policy=v[3];
         StringReplace(v[4],"/","\\"); screens[i].file=v[4];
         if(outcome) PairIndex(v[2],v[3]);
        }
     }
   return true;
  }
bool ReadTable(const int table,const string file,const string header)
  {
   uchar bytes[];
   int h=FileOpen(bundle_root+file,FILE_BIN|FILE_READ|FILE_COMMON|FILE_SHARE_READ);
   if(h==INVALID_HANDLE) { bundle_error="Cannot open "+file; return false; }
   ulong size=FileSize(h);
   bool complete=size>0 && size<=128*1024*1024 && FileReadArray(h,bytes,0,(int)size)==size;
   FileClose(h);
   if(!complete) { bundle_error="Empty, oversized or incomplete "+file; return false; }
   int bom=ArraySize(bytes)>=3 && bytes[0]==239 && bytes[1]==187 && bytes[2]==191 ? 3 : 0;
   string text=CharArrayToString(bytes,bom,(int)size-bom,CP_UTF8); ArrayFree(bytes);
   string columns[],row[],error="";
   int count=StringSplit(header,' ',columns),pos=0,number=0;
   while(pos<StringLen(text))
     {
      number++;
      if(!NextRow(text,pos,row,error)) break;
      if(ArraySize(row)!=count) { error="wrong field count"; break; }
      if(number==1)
        {
         for(int k=0;k<count;k++) if(columns[k]!=row[k]) { error="expected header "+columns[k]; break; }
         if(error!="") break;
        }
      else if(!AddRow(table,row,error)) break;
     }
   if(error!="" || number==0) { bundle_error=StringFormat("%s row %d: %s",file,number,error); return false; }
   return true;
  }
bool LoadBundle(const string name)
  {
   ArrayFree(cases); ArrayFree(levels); ArrayFree(screens); ArrayFree(pairs); bundle_error="";
   if(!RelativePath(name,true)) { bundle_error="Choose a bundle folder in EA inputs"; return false; }
   bundle_root="btm\\review\\"+name+"\\";
   if(!FileIsExist(bundle_root+"manifest.ready",FILE_COMMON)) { bundle_error="Waiting for manifest.ready"; return false; }
   if(!ReadTable(0,"cases.tsv","id symbol tf direction score signal_bar_open decision_time core base plus_m15 mtf summary") ||
      !ReadTable(1,"levels.tsv","id role price start end color style width") ||
      !ReadTable(2,"screens.tsv","id view mode policy file") || !ReadTable(3,"metrics.tsv","mode policy text")) return false;
   if(!FileIsExist(bundle_root+"manifest.ready",FILE_COMMON)) { bundle_error="Publication interrupted"; return false; }
   return true;
  }
