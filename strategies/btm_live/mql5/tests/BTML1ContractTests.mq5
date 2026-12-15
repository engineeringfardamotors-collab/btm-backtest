#property strict
#include "../BTML1Contract.mqh"

void OnStart()
{
   int failures=0;
   datetime day=D'2026.12.07 00:00:00';
   long start=((long)day+30600)*1000;
   if(L1InSession(start-1,day,120,false) || !L1InSession(start,day,120,false) ||
      !L1InSession(start+7199999,day,120,false) || L1InSession(start+7200000,day,120,false)) failures++;
   if(L1InSession(start+7200000,day,120,true)!=true || L1PilotDay(D'2026.12.12 00:00:00')) failures++;
   string why;
   if(L1Verdict("BUY",101,101,99,why)!="FAIL" || why!="EDGE") failures++;
   if(L1Verdict("BUY",102,99,101,why)!="PASS" || why!="ABOVE") failures++;
   if(L1Verdict("SELL",98,101,99,why)!="PASS" || why!="BELOW") failures++;
   if(L1Verdict("BUY",0,99,0,why)!="UNKNOWN" || why!="MISSING_BID_B") failures++;
   if(!L1MatchesTime("2026-12-07T10:17:23.123+03:30","2026-12-07T10:17") ||
      L1MatchesTime("2026-12-07T10:17:23.123+03:30","2026-12-07T10:17:23.124") ||
      L1MatchesTime("2026-12-07T10:17:23+03:30","2026-12-07T10:17:23.000")) failures++;
   string fields[];
   if(L1Fields("M\tx\t",fields)!=3 || fields[2]!="") failures++;
   if(!L1Lines("H\nZ\n",fields) || ArraySize(fields)!=2 || fields[1]!="Z" || L1Lines("H\nZ",fields)) failures++;
   L1Publication publication;
   if(publication.Observe("OLD",false)!="BASELINE_OR_UNPROVED_START" || publication.Observe("OLD",false)!="" ||
      publication.Observe("A",false)!="NEW" || publication.Observe("A",false)!="" ||
      publication.Observe("B",false)!="NEW" || publication.Observe("OLD",false)!="IDENTITY_REUSED" ||
      publication.Observe("OLD",false)!="") failures++;
   publication.Gap();
   if(publication.Observe("C",false)!="BASELINE_OR_UNPROVED_START" || publication.Observe("D",false)!="NEW") failures++;
   Print("BTML1 assertions: ",failures," failures");
}
