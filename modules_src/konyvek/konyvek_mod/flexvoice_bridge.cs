// Private x86 host for the unmodified FlexVoice wrapper. No audio device or NVDA API.
using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
class FlexVoiceBridge {
    const string DLL="fvwrap.dll";
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl,CharSet=CharSet.Ansi)]
    static extern IntPtr fvwrap_create(string data,string speaker,int language,int rate,int bits);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern void fvwrap_destroy(IntPtr h);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern int fvwrap_setRatePercent(IntPtr h,int rate);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern int fvwrap_setVolumePercent(IntPtr h,int volume);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern void fvwrap_begin(IntPtr h);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern void fvwrap_addTextUtf8(IntPtr h,byte[] text);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern int fvwrap_commit(IntPtr h,int count);
    [DllImport(DLL,CallingConvention=CallingConvention.Cdecl)]
    static extern int fvwrap_read(IntPtr h,out int type,out int value,[Out] byte[] audio,int capacity);
    static int Main(string[] args) {
        IntPtr handle=IntPtr.Zero;
        try {
            if(args.Length!=3)throw new Exception("language voice rate required");
            string language=args[0],voice=args[1];
            if(language!="Hungarian" && language!="English")throw new Exception("Invalid language");
            if(voice.IndexOfAny(new char[]{'/', '\\', '.', ':'})>=0)throw new Exception("Invalid voice");
            string folder=AppDomain.CurrentDomain.BaseDirectory;
            string speaker=Path.Combine(folder,language,"Voices",voice+".tav");
            handle=fvwrap_create(folder,speaker,language=="Hungarian"?0x040e:0x0409,16000,16);
            if(handle==IntPtr.Zero)throw new Exception("FlexVoice initialization failed");
            fvwrap_setRatePercent(handle,int.Parse(args[2]));
            fvwrap_setVolumePercent(handle,100);
            Console.InputEncoding=new UTF8Encoding(false);
            byte[] text=Encoding.UTF8.GetBytes(Console.In.ReadToEnd()+"\0");
            fvwrap_begin(handle);fvwrap_addTextUtf8(handle,text);
            if(fvwrap_commit(handle,1)<0)throw new Exception("FlexVoice commit failed");
            var clock=Stopwatch.StartNew();var pcm=new MemoryStream();var buffer=new byte[8192];
            bool done=false;long lastActivity=0;
            while(true) {
                if(clock.ElapsedMilliseconds>25000)throw new Exception("FlexVoice render timed out");
                int type,value;int n=fvwrap_read(handle,out type,out value,buffer,buffer.Length);
                if(type==4)throw new Exception("FlexVoice error "+value);
                if(type==1 && n>0) { pcm.Write(buffer,0,n);lastActivity=clock.ElapsedMilliseconds; }
                if(type==3) { done=true;lastActivity=clock.ElapsedMilliseconds; }
                // The old engine's audio callbacks can trail its DONE notification.
                if(type==0 && done && clock.ElapsedMilliseconds-lastActivity>250)break;
                if(type==0)Thread.Sleep(2);
            }
            if(pcm.Length==0)throw new Exception("FlexVoice returned no audio");
            var output=new BinaryWriter(Console.OpenStandardOutput());
            output.Write(Encoding.ASCII.GetBytes("RIFF"));output.Write((uint)(36+pcm.Length));
            output.Write(Encoding.ASCII.GetBytes("WAVEfmt "));output.Write((uint)16);
            output.Write((ushort)1);output.Write((ushort)1);output.Write((uint)16000);
            output.Write((uint)32000);output.Write((ushort)2);output.Write((ushort)16);
            output.Write(Encoding.ASCII.GetBytes("data"));output.Write((uint)pcm.Length);
            pcm.Position=0;pcm.CopyTo(output.BaseStream);output.Flush();return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message);return 1; }
        finally { if(handle!=IntPtr.Zero)fvwrap_destroy(handle); }
    }
}
