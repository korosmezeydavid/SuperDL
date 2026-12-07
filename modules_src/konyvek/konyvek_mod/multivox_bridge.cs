// Original engine stays unchanged. Standard SAPI4 ABI from the supplied SDK.
// An in-memory PCM audio destination acknowledges native bookmarks directly.
using System;using System.IO;using System.Text;using System.Runtime.InteropServices;using System.Threading;using System.Diagnostics;
[StructLayout(LayoutKind.Sequential)] public struct SData {public IntPtr p;public uint n;}
[ComVisible(true),Guid("F546B340-C743-11cd-80E5-00AA003E4B50"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] public interface IAudio {
 [PreserveSig]int Flush();[PreserveSig]int LevelGet(out uint v);[PreserveSig]int LevelSet(uint v);[PreserveSig]int PassNotify(IntPtr p,Guid id);[PreserveSig]int PosnGet(out ulong p);[PreserveSig]int Claim();[PreserveSig]int UnClaim();[PreserveSig]int Start();[PreserveSig]int Stop();[PreserveSig]int TotalGet(out ulong p);[PreserveSig]int ToFileTime(IntPtr p,IntPtr t);[PreserveSig]int WaveFormatGet(out SData d);[PreserveSig]int WaveFormatSet(SData d);
}
[ComVisible(true),Guid("2EC34DA0-C743-11cd-80E5-00AA003E4B50"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] public interface IAudioDest {
 [PreserveSig]int FreeSpace(out uint n,out int eof);[PreserveSig]int DataSet(IntPtr p,uint n);[PreserveSig]int BookMark(uint n);
}
[ComVisible(true),ClassInterface(ClassInterfaceType.None)]public class Sink:IAudio,IAudioDest {
 public IntPtr destPointer;public static int rate=11025,bits=16; public MemoryStream pcm=new MemoryStream();public byte[] format;public volatile bool stopped=false; public long last=0;
 public int Flush(){return 0;}public int LevelGet(out uint v){v=0xffffffff;return 0;}public int LevelSet(uint v){return 0;}public int PassNotify(IntPtr p,Guid id){if(destPointer!=IntPtr.Zero)Marshal.Release(destPointer);destPointer=p;if(p!=IntPtr.Zero)Marshal.AddRef(p);return 0;}public int PosnGet(out ulong p){p=(ulong)pcm.Length;return 0;}public int Claim(){return 0;}public int UnClaim(){stopped=true;return 0;}public int Start(){return 0;}public int Stop(){stopped=true;return 0;}public int TotalGet(out ulong p){return PosnGet(out p);}public int ToFileTime(IntPtr p,IntPtr t){return unchecked((int)0x80004001);}public int WaveFormatGet(out SData d){var m=new MemoryStream();var w=new BinaryWriter(m);w.Write((ushort)1);w.Write((ushort)1);w.Write((uint)rate);w.Write((uint)(rate*bits/8));w.Write((ushort)(bits/8));w.Write((ushort)bits);w.Write((ushort)0);byte[] f=m.ToArray();d=new SData{p=Marshal.AllocCoTaskMem(f.Length),n=(uint)f.Length};Marshal.Copy(f,0,d.p,f.Length);format=f;return 0;}public int WaveFormatSet(SData d){format=new byte[d.n];Marshal.Copy(d.p,format,0,(int)d.n);return 0;}
 public int FreeSpace(out uint n,out int eof){n=1048576;eof=0;return 0;}public int DataSet(IntPtr p,uint n){byte[] b=new byte[n];Marshal.Copy(p,b,0,(int)n);lock(pcm)pcm.Write(b,0,b.Length);last=DateTime.UtcNow.Ticks;return 0;}[UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int Mark(IntPtr p,uint n,int flush);public static void MarkCallback(IntPtr p,uint n){var f=(Mark)Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(p),6*IntPtr.Size),typeof(Mark));f(p,n,0);}public int BookMark(uint n){if(destPointer!=IntPtr.Zero)MarkCallback(destPointer,n);return 0;}
}
class MultivoxBridge {
 [DllImport("advapi32.dll")]static extern int RegOverridePredefKey(IntPtr key,IntPtr replacement);
 static Microsoft.Win32.RegistryKey registry;

 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]static extern IntPtr LoadLibrary(string path);
 [DllImport("kernel32.dll",CharSet=CharSet.Ansi)]static extern IntPtr GetProcAddress(IntPtr library,string name);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int GetClass(ref Guid c,ref Guid i,out IntPtr p);
 [DllImport("ole32.dll")]static extern int CoInitialize(IntPtr p);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int Create(IntPtr self,IntPtr outer,ref Guid id,out IntPtr p);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int Next(IntPtr self,uint n,IntPtr info,out uint fetched);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int Select(IntPtr self,Guid mode,out IntPtr central,IntPtr audio);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)]delegate int TextData(IntPtr self,int charset,uint flags,SData data,IntPtr notify,Guid iid);
 static T Method<T>(IntPtr p,int slot){return (T)(object)Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(p),slot*IntPtr.Size),typeof(T));}
 static void Check(int h){if(h<0)Marshal.ThrowExceptionForHR(h);}
 [STAThread]static int Main(string[] args){try{
 if(args.Length!=2 || args[1].Length!=32)throw new Exception("Invalid host arguments");registry=Microsoft.Win32.Registry.CurrentUser.CreateSubKey("Software\\ClipboardTTS\\MultivoxHost-"+args[1]);
 // Legacy initialization probes this key; it exists only in our private view.
 registry.CreateSubKey("SOFTWARE\\Policies").Close();foreach(string key in new string[]{"SOFTWARE\\BME-TTT\\Multivox 4"})using(var k=registry.CreateSubKey(key)){k.SetValue("InstallDir",AppDomain.CurrentDomain.BaseDirectory);}
 Check(RegOverridePredefKey(new IntPtr(unchecked((int)0x80000002)),registry.Handle.DangerousGetHandle()));
 CoInitialize(IntPtr.Zero);Guid cls=new Guid("8C1D2A20-33E5-11d5-ABA9-0050BF0BF22D"),iid=new Guid("00000001-0000-0000-C000-000000000046");IntPtr factory,en;
 IntPtr library=LoadLibrary(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"mvox4tts.dll"));var get=(GetClass)Marshal.GetDelegateForFunctionPointer(GetProcAddress(library,"DllGetClassObject"),typeof(GetClass));Check(get(ref cls,ref iid,out factory));iid=new Guid("6B837B20-4A47-101B-931A-00AA0047BA4F");Check(Method<Create>(factory,3)(factory,IntPtr.Zero,ref iid,out en));
 IntPtr info=Marshal.AllocCoTaskMem(4096);int index=0,chosen=args.Length>0?int.Parse(args[0]):-1;Guid mode=Guid.Empty;
 while(true){uint fetched;int h=Method<Next>(en,3)(en,1,info,out fetched);if(h<0)Check(h);if(fetched==0)break;
 if(chosen<0)Console.WriteLine(index+" "+Marshal.PtrToStringUni(IntPtr.Add(info,1080)));
 if(index==chosen){mode=(Guid)Marshal.PtrToStructure(IntPtr.Add(info,1064),typeof(Guid));break;}index++;}
 if(chosen<0)return 0;if(mode==Guid.Empty)throw new Exception("Unknown voice");
 
 Sink sink=new Sink();IntPtr audio=Marshal.GetIUnknownForObject(sink),central;Check(Method<Select>(en,7)(en,mode,out central,audio));
 Console.InputEncoding=new UTF8Encoding(false);string text=Console.In.ReadToEnd().Replace("*"," ").Replace("\\"," ");byte[] bytes=Encoding.Unicode.GetBytes(text+"\0");IntPtr input=Marshal.AllocCoTaskMem(bytes.Length);Marshal.Copy(bytes,0,input,bytes.Length);
 Check(Method<TextData>(central,7)(central,0,0,new SData{p=input,n=(uint)bytes.Length},IntPtr.Zero,Guid.Empty));
 Stopwatch clock=Stopwatch.StartNew();while(!sink.stopped || DateTime.UtcNow.Ticks-sink.last<2500000){if(clock.ElapsedMilliseconds>25000)throw new Exception("Timeout pcm="+sink.pcm.Length+" done="+sink.stopped);System.Windows.Forms.Application.DoEvents();Thread.Sleep(2);}
 if(sink.pcm.Length==0||sink.format==null)throw new Exception("No audio");BinaryWriter w=new BinaryWriter(Console.OpenStandardOutput());w.Write(Encoding.ASCII.GetBytes("RIFF"));w.Write((uint)(36+sink.pcm.Length));w.Write(Encoding.ASCII.GetBytes("WAVEfmt "));w.Write((uint)16);w.Write(sink.format,0,16);w.Write(Encoding.ASCII.GetBytes("data"));w.Write((uint)sink.pcm.Length);sink.pcm.Position=0;sink.pcm.CopyTo(w.BaseStream);w.Flush();GC.KeepAlive(sink);return 0;
 }catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}}
}

