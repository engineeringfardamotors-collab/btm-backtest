#ifndef BTM_L1_CONTRACT
#define BTM_L1_CONTRACT
const string L1_ROOT="btm_live\\";
const string L1_RAW="BTML1-RAW-1";
const string L1_REVIEW="BTML1-REVIEW-1";

bool L1PilotDay(const datetime session_day)
{
   return session_day>=D'2026.12.07 00:00:00' && session_day<=D'2026.12.11 00:00:00' && (long)session_day%86400==0;
}

bool L1InSession(const long ms,const datetime session_day,const int offset,const bool utc_basis)
{
   if(!L1PilotDay(session_day) || offset < -840 || offset > 840) return false;
   long start=((long)session_day+23400+(utc_basis ? 0 : offset*60))*1000;
   return ms>=start && ms<start+7200000;
}

bool L1PriceOK(const double value)
{
   return MathIsValidNumber(value) && value>0 && value!=EMPTY_VALUE;
}

string L1Price(const double value,const int digits)
{
   return L1PriceOK(value) ? DoubleToString(value,digits) : "";
}

string L1Verdict(const string side,const double bid,const double a,const double b,string &why)
{
   string missing="";
   if(!L1PriceOK(bid)) missing="BID";
   if(!L1PriceOK(a)) missing+=(missing=="" ? "" : "_")+"A";
   if(!L1PriceOK(b)) missing+=(missing=="" ? "" : "_")+"B";
   if(missing!="") { why="MISSING_"+missing; return "UNKNOWN"; }
   double lo=MathMin(a,b),hi=MathMax(a,b);
   if(bid==lo || bid==hi) { why="EDGE"; return "FAIL"; }
   if(bid>lo && bid<hi) { why="INSIDE"; return "FAIL"; }
   if(side=="BUY" && bid>hi) { why="ABOVE"; return "PASS"; }
   if(side=="SELL" && bid<lo) { why="BELOW"; return "PASS"; }
   why="WRONG_SIDE";
   return "FAIL";
}

bool L1Token(const string text)
{
   int n=StringLen(text);
   if(n<1 || n>100 || text=="." || text=="..") return false;
   for(int i=0;i<n;i++)
   {
      ushort c=StringGetCharacter(text,i);
      if(!((c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') || c=='.' || c=='_' || c=='-')) return false;
   }
   return true;
}

bool L1MatchesTime(const string stamp,string query)
{
   StringTrimLeft(query); StringTrimRight(query);
   StringReplace(query," ","T");
   int n=StringLen(query);
   if(n!=16 && n!=19 && n!=23) return false;
   int zone=StringFind(stamp,"+",19);
   return zone>=n && StringSubstr(stamp,0,n)==query;
}

// Read exact stored bytes: line ending or encoding changes invalidate the package.
bool L1Read(const string path,uchar &data[])
{
   int f=FileOpen(path,FILE_READ|FILE_BIN|FILE_SHARE_READ|FILE_COMMON);
   if(f==INVALID_HANDLE) return false;
   ulong size=FileSize(f);
   bool ok=false;
   if(size>0 && size<=134217728 && ArrayResize(data,(int)size)==(int)size)
      ok=FileReadArray(f,data,0,(int)size)==(uint)size;
   FileClose(f);
   return ok;
}

string L1Hash(const uchar &data[])
{
   uchar key[],digest[];
   if(CryptEncode(CRYPT_HASH_SHA256,data,key,digest)!=32) return "";
   string result="";
   for(int i=0;i<32;i++) result+=StringFormat("%02x",(int)digest[i]);
   return result;
}

string L1Text(const uchar &data[])
{
   return CharArrayToString(data,0,ArraySize(data),CP_UTF8);
}

int L1Fields(string text,string &fields[])
{
   if(StringLen(text)>0 && StringGetCharacter(text,StringLen(text)-1)==13)
      text=StringSubstr(text,0,StringLen(text)-1);
   // Appending a sentinel preserves optional empty fields on every terminal build.
   int n=StringSplit(text+"\t!",9,fields);
   if(n<2) return 0;
   ArrayResize(fields,n-1);
   return n-1;
}

bool L1Lines(const string text,string &lines[])
{
   int len=StringLen(text);
   if(len<2 || StringGetCharacter(text,len-1)!=10) return false;
   return StringSplit(StringSubstr(text,0,len-1),10,lines)>0;
}

class L1Publication
{
   string current,seen[];
   bool baseline;
   void Remember(const string key)
   {
      int n=ArraySize(seen);
      if(ArrayResize(seen,n+1)==n+1) seen[n]=key;
   }
public:
   L1Publication() { current=""; baseline=true; }
   void Gap() { baseline=true; current=""; }
   string Observe(const string key,const bool boundary_proved)
   {
      if(baseline)
      {
         baseline=false;
         if(key!="NONE" && !boundary_proved)
         { current=key; Remember(key); return "BASELINE_OR_UNPROVED_START"; }
      }
      if(key==current) return "";
      current=key;
      if(key=="NONE") return "";
      for(int i=0;i<ArraySize(seen);i++) if(seen[i]==key) return "IDENTITY_REUSED";
      Remember(key);
      return "NEW";
   }
};

bool L1BarExists(const string symbol,const ENUM_TIMEFRAMES tf,const datetime t)
{
   if(t<=0) return false;
   int shift=iBarShift(symbol,tf,t,true);
   return shift>=0 && iTime(symbol,tf,shift)==t;
}
#endif
