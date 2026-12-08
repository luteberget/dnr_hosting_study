using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Sintef.Pgo.Core;
using Sintef.Pgo.Core.IO;
using Sintef.Pgo.DataContracts;

namespace PgoDriver
{
	/// <summary>
	/// A compact, index based copy of a PGO <see cref="PowerNetwork"/>. Units are those of the network files: kV, MW,
	/// Mvar, ohm and A (PGO's current, sqrt(3) times the phase current). Networks with transformers are not supported.
	/// </summary>
	public class Grid
	{
		/// <summary>Number of buses and lines</summary>
		public readonly int N, E;
		/// <summary>Names</summary>
		public readonly string[] BusNames, LineNames;
		/// <summary>Line ends (bus indices)</summary>
		public readonly int[] Fr, To;
		/// <summary>Line resistance and reactance (ohm), current limit (A, infinity if unrated)</summary>
		public readonly double[] R, X, IMax;
		/// <summary>Line is switchable</summary>
		public readonly bool[] Switchable;
		/// <summary>Indices of the switchable lines</summary>
		public readonly int[] SwitchLines;
		/// <summary>Bus is a consumer (voltage limits are checked at consumers)</summary>
		public readonly bool[] IsConsumer;
		/// <summary>Voltage limits (kV) of every bus other than providers (0 and infinity at providers)</summary>
		public readonly double[] VMin, VMax;
		/// <summary>Provider bus indices</summary>
		public readonly int[] Providers;
		/// <summary>Provider voltage squared (kV^2)</summary>
		public readonly double[] ProvV2;
		/// <summary>Provider active capacity (MW, infinity if none)</summary>
		public readonly double[] ProvCap;
		/// <summary>Lines at each bus</summary>
		public readonly List<int>[] Adj;
		/// <summary>Index lookup</summary>
		public readonly Dictionary<string, int> BusIdx, LineIdx;
		/// <summary>Consumer bus indices</summary>
		public readonly int[] Consumers;
		/// <summary>The PGO network</summary>
		public readonly PowerNetwork Network;

		/// <summary>Builds the compact grid</summary>
		public Grid(PowerNetwork net)
		{
			Network = net;
			if (net.Buses.Any(b => b.IsTransformer))
				throw new NotSupportedException("networks with transformers are not supported");
			var buses = net.Buses.ToList();
			var lines = net.Lines.ToList();
			N = buses.Count; E = lines.Count;
			BusNames = buses.Select(b => b.Name).ToArray();
			LineNames = lines.Select(l => l.Name).ToArray();
			BusIdx = new Dictionary<string, int>();
			for (int i = 0; i < N; i++) BusIdx[BusNames[i]] = i;
			LineIdx = new Dictionary<string, int>();
			for (int i = 0; i < E; i++) LineIdx[LineNames[i]] = i;
			Fr = lines.Select(l => BusIdx[l.Node1.Name]).ToArray();
			To = lines.Select(l => BusIdx[l.Node2.Name]).ToArray();
			R = lines.Select(l => l.Impedance.Real).ToArray();
			X = lines.Select(l => l.Impedance.Imaginary).ToArray();
			IMax = lines.Select(l => double.IsNaN(l.IMax) || l.IMax <= 0 ? double.PositiveInfinity : l.IMax).ToArray();
			Switchable = lines.Select(l => l.IsSwitchable).ToArray();
			SwitchLines = Enumerable.Range(0, E).Where(e => Switchable[e]).ToArray();
			IsConsumer = buses.Select(b => b.IsConsumer).ToArray();
			VMin = buses.Select(b => b.IsProvider ? 0.0 : b.VMin / 1e3).ToArray();
			VMax = buses.Select(b => b.IsProvider ? double.PositiveInfinity : b.VMax / 1e3).ToArray();
			Consumers = Enumerable.Range(0, N).Where(i => IsConsumer[i]).ToArray();
			Providers = Enumerable.Range(0, N).Where(i => buses[i].IsProvider).ToArray();
			ProvV2 = Providers.Select(i => Math.Pow(buses[i].GeneratorVoltage / 1e3, 2)).ToArray();
			ProvCap = Providers.Select(i =>
			{
				double c = buses[i].ActiveGenerationCapacity;
				return double.IsNaN(c) || c <= 0 || double.IsInfinity(c) ? double.PositiveInfinity : c / 1e6;
			}).ToArray();
			Adj = new List<int>[N];
			for (int i = 0; i < N; i++) Adj[i] = new List<int>();
			for (int e = 0; e < E; e++) { Adj[Fr[e]].Add(e); Adj[To[e]].Add(e); }
		}

		/// <summary>Reads network.json of a case folder</summary>
		public static PowerNetwork ReadNetwork(string dir)
		{
			using var s = File.OpenRead(Path.Combine(dir, "network.json"));
			return PgoJsonParser.ParseNetworkFromJson(s);
		}

		/// <summary>Reads start.json of a case folder as a PGO configuration</summary>
		public static NetworkConfiguration ReadStart(PowerNetwork net, string dir)
			=> PgoJsonParser.ParseConfiguration(net, JsonConvert.DeserializeObject<SinglePeriodSettings>(File.ReadAllText(Path.Combine(dir, "start.json"))));

		/// <summary>Open flags of a PGO configuration</summary>
		public bool[] OpenOf(NetworkConfiguration c)
		{
			var open = new bool[E];
			var lines = Network.Lines.ToList();
			for (int e = 0; e < E; e++) open[e] = lines[e].IsSwitchable && c.IsOpen(lines[e]);
			return open;
		}

		/// <summary>Open flags from the names of the open switches (others closed)</summary>
		public bool[] OpenOf(IEnumerable<string> openNames)
		{
			var open = new bool[E];
			foreach (var n in openNames)
			{
				if (!LineIdx.TryGetValue(n, out int e) || !Switchable[e])
					throw new ArgumentException($"not a switchable line: {n}");
				open[e] = true;
			}
			return open;
		}

		/// <summary>A key of the configuration (the open switch indices)</summary>
		public string Key(bool[] open) => string.Join(",", SwitchLines.Where(e => open[e]));

		/// <summary>Names of the open switches, sorted</summary>
		public List<string> OpenNames(bool[] open) => SwitchLines.Where(e => open[e]).Select(e => LineNames[e]).OrderBy(x => x, StringComparer.Ordinal).ToList();

		/// <summary>Switch actions between two configurations (switches whose state differs)</summary>
		public int Actions(bool[] a, bool[] b)
		{
			int n = 0;
			foreach (int e in SwitchLines) if (a[e] != b[e]) n++;
			return n;
		}

		/// <summary>The PGO configuration with these open switches</summary>
		public NetworkConfiguration ToConfiguration(bool[] open, NetworkConfiguration template)
		{
			var cfg = new NetworkConfiguration(template);
			var lines = Network.Lines.ToList();
			for (int e = 0; e < E; e++)
				if (Switchable[e]) cfg.SetSwitch(lines[e], open[e]);
			return cfg;
		}
	}

	/// <summary>A radial configuration as a forest: BFS order from the providers, parent bus and line of each bus</summary>
	public class Tree
	{
		/// <summary>Parent bus, parent line, root provider (bus index) and depth per bus. -1 where not reached</summary>
		public int[] Parent, PLine, Root, Depth;
		/// <summary>Buses in BFS order, providers excluded</summary>
		public int[] Order;
		/// <summary>Bus is reached from a provider</summary>
		public bool[] Reached;
		/// <summary>Number of buses reached, providers included</summary>
		public int ReachedCount;

		/// <summary>The tree of a configuration, or null if it has a cycle or leaves a consumer unsupplied</summary>
		public static Tree Build(Grid g, bool[] open)
		{
			int N = g.N;
			var t = new Tree { Parent = new int[N], PLine = new int[N], Root = new int[N], Depth = new int[N] };
			var reached = t.Reached = new bool[N];
			for (int i = 0; i < N; i++) { t.Parent[i] = -1; t.PLine[i] = -1; t.Root[i] = -1; }
			var order = new List<int>(N);
			var queue = new int[N];
			foreach (int p in g.Providers)
			{
				if (reached[p]) return null;           // two providers joined by closed lines
				reached[p] = true; t.Root[p] = p;
				int head = 0, tail = 0;
				queue[tail++] = p;
				while (head < tail)
				{
					int u = queue[head++];
					foreach (int e in g.Adj[u])
					{
						if (open[e] || e == t.PLine[u]) continue;
						int v = g.Fr[e] == u ? g.To[e] : g.Fr[e];
						if (reached[v]) return null;   // cycle
						reached[v] = true; t.Parent[v] = u; t.PLine[v] = e; t.Root[v] = p; t.Depth[v] = t.Depth[u] + 1;
						queue[tail++] = v;
						order.Add(v);
					}
				}
			}
			foreach (int c in g.Consumers)
				if (!reached[c]) return null;
			t.Order = order.ToArray();
			t.ReachedCount = order.Count + g.Providers.Length;
			return t;
		}

		/// <summary>Lines on the path from bus n up to its provider</summary>
		public List<int> PathToRoot(int n)
		{
			var res = new List<int>();
			while (n >= 0 && PLine[n] >= 0) { res.Add(PLine[n]); n = Parent[n]; }
			return res;
		}

		/// <summary>The lines that closing the open line e puts on a cycle, or on the path between two providers. Opening any
		/// one of them gives a radial configuration again.</summary>
		public List<int> CycleOf(Grid g, int e)
		{
			int a = g.Fr[e], b = g.To[e];
			if (!Reached[a] || !Reached[b]) return new List<int>();
			if (Root[a] != Root[b])
			{
				var p = PathToRoot(a);
				p.AddRange(PathToRoot(b));
				return p;
			}
			var res = new List<int>();
			while (Depth[a] > Depth[b]) { res.Add(PLine[a]); a = Parent[a]; }
			while (Depth[b] > Depth[a]) { res.Add(PLine[b]); b = Parent[b]; }
			while (a != b) { res.Add(PLine[a]); a = Parent[a]; res.Add(PLine[b]); b = Parent[b]; }
			return res;
		}
	}

	/// <summary>Loads per period and consumer, and the customer's signed profile</summary>
	public class Loads
	{
		/// <summary>Number of periods and consumers</summary>
		public readonly int T, C;
		/// <summary>Bus index of each consumer column</summary>
		public readonly int[] ConsBus;
		/// <summary>Active and reactive load (MW, Mvar), period major [t * C + k]</summary>
		public readonly double[] P, Q;
		/// <summary>Customer bus index (-1 for none)</summary>
		public readonly int CustomerBus;
		/// <summary>Customer's signed profile per period (the customer's load is size times profile)</summary>
		public readonly double[] Profile;

		/// <summary>Constructor</summary>
		public Loads(int[] consBus, double[] p, double[] q, int customerBus, double[] profile)
		{
			ConsBus = consBus; C = consBus.Length; P = p; Q = q; CustomerBus = customerBus; Profile = profile;
			T = p.Length / Math.Max(1, C);
		}

		/// <summary>
		/// Reads year.json (T, consumers, dtype float32 or float64, optional customer and profile) and year.bin (P then Q,
		/// period major, MW and Mvar) of a case folder
		/// </summary>
		public static Loads Read(Grid g, string dir, string name = "year")
		{
			var h = JObject.Parse(File.ReadAllText(Path.Combine(dir, name + ".json")));
			int T = h["T"].Value<int>();
			var cons = h["consumers"].Select(x => g.BusIdx[x.Value<string>()]).ToArray();
			int n = T * cons.Length;
			bool f64 = (h["dtype"]?.Value<string>() ?? "float32") == "float64";
			var p = new double[n]; var q = new double[n];
			using (var br = new BinaryReader(File.OpenRead(Path.Combine(dir, name + ".bin"))))
			{
				foreach (var a in new[] { p, q })
				{
					if (f64)
						Buffer.BlockCopy(br.ReadBytes(n * 8), 0, a, 0, n * 8);
					else
					{
						var f = new float[n];
						Buffer.BlockCopy(br.ReadBytes(n * 4), 0, f, 0, n * 4);
						for (int i = 0; i < n; i++) a[i] = f[i];
					}
				}
			}
			string cust = h["customer"]?.Value<string>();
			var prof = h["profile"]?.Select(x => x.Value<double>()).ToArray();
			return new Loads(cons, p, q, cust == null ? -1 : g.BusIdx[cust], prof);
		}

		/// <summary>The periods [t0, t0 + n) once per scenario, each scenario's loads and customer profile times (1 + b)</summary>
		public Loads Window(int t0, int n, double[] scenarios)
		{
			int S = scenarios.Length;
			var p = new double[S * n * C]; var q = new double[S * n * C]; var prof = Profile == null ? null : new double[S * n];
			for (int k = 0; k < S; k++)
			{
				double f = 1 + scenarios[k];
				for (int i = 0; i < n * C; i++) { p[(k * n) * C + i] = P[t0 * C + i] * f; q[(k * n) * C + i] = Q[t0 * C + i] * f; }
				if (prof != null) for (int i = 0; i < n; i++) prof[k * n + i] = Profile[t0 + i] * f;
			}
			return new Loads(ConsBus, p, q, CustomerBus, prof);
		}

		/// <summary>A copy with the load of consumer k scaled by factor[k]</summary>
		public Loads Scaled(double[] factor)
		{
			var p = new double[P.Length]; var q = new double[Q.Length];
			for (int t = 0; t < T; t++)
				for (int k = 0; k < C; k++) { p[t * C + k] = P[t * C + k] * factor[k]; q[t * C + k] = Q[t * C + k] * factor[k]; }
			return new Loads(ConsBus, p, q, CustomerBus, Profile);
		}
	}
}
