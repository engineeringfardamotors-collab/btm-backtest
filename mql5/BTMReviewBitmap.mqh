// Decode Windows BI_RGB records directly from Common/Files; never open market series.
uint BmpWord(const uchar &b[],const int at)
  { return (uint)b[at]|((uint)b[at+1]<<8); }
uint BmpDword(const uchar &b[],const int at)
  { return BmpWord(b,at)|(BmpWord(b,at+2)<<16); }
bool BitmapResource(const string file,const string resource,const int max_w,const int max_h,string &error)
  {
   int h=FileOpen(bundle_root+file,FILE_READ|FILE_BIN|FILE_COMMON|FILE_SHARE_READ);
   if(h==INVALID_HANDLE) { error="Cannot open "+file; return false; }
   uchar b[]; ulong size=FileSize(h);
   bool complete=size>=54 && size<=128*1024*1024 && FileReadArray(h,b,0,(int)size)==size;
   FileClose(h);
   if(!complete) { error="Incomplete/oversized BMP: "+file; return false; }
   uint offset=BmpDword(b,10),dib=BmpDword(b,14),bits=BmpWord(b,28);
   int w=(int)BmpDword(b,18),signed_h=(int)BmpDword(b,22);
   if(BmpWord(b,0)!=0x4d42 || dib<40 || (ulong)14+dib>offset || BmpWord(b,26)!=1 ||
      BmpDword(b,30)!=0 || (bits!=24 && bits!=32) || w<1 || w>32768 || signed_h==0 || MathAbs((long)signed_h)>32768)
     { error="Expected an uncompressed 24/32-bit BMP: "+file; return false; }
   int height=(int)MathAbs(signed_h),channels=(int)bits/8,stride=(w*channels+3)&~3;
   if((ulong)offset+(ulong)stride*height>size) { error="Truncated pixel array: "+file; return false; }
   double scale=MathMin(1.0,MathMin((double)MathMax(1,max_w)/w,(double)MathMax(1,max_h)/height));
   int dw=(int)MathMax(1,MathFloor(w*scale)),dh=(int)MathMax(1,MathFloor(height*scale));
   uint pixels[];
   if((long)dw*dh>33554432 || ArrayResize(pixels,dw*dh)!=dw*dh) { error="Image exceeds resource memory"; return false; }
   for(int y=0;y<dh;y++)
     {
      int sy=(int)((long)y*height/dh);
      int scan=(int)offset+(signed_h>0 ? height-1-sy : sy)*stride;
      for(int x=0;x<dw;x++)
        {
         int p=scan+(int)((long)x*w/dw)*channels;
         pixels[y*dw+x]=0xff000000|((uint)b[p+2]<<16)|((uint)b[p+1]<<8)|b[p];
        }
     }
   if(ResourceCreate(resource,pixels,dw,dh,0,0,0,COLOR_FORMAT_ARGB_NORMALIZE)) return true;
   error="Cannot create bitmap resource: "+(string)GetLastError(); return false;
  }
