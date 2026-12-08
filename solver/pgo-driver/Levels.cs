using System;
using System.Collections.Generic;
using System.Linq;

namespace PgoDriver
{
	/// <summary>The result of one level</summary>
	public class LevelResult
	{
		/// <summary>Level name</summary>
		public string Name;
		/// <summary>The largest size (MW) at which a schedule was found, and the smallest at which the level's own search
		/// found none (infinity if none failed)</summary>
		public double Size, Upper = double.PositiveInfinity;
		/// <summary>The schedule at <see cref="Size"/>. Until a search finds one, the normal configuration all year.</summary>
		public LevelSchedule Schedule;
		/// <summary>Open flags of the pool of the search that found the schedule, by pool index</summary>
		public Dictionary<int, bool[]> Configs = new Dictionary<int, bool[]>();
	}

	/// <summary>
	/// Firm capacity at the time scales F (static), S2 (two seasons) and H (hourly). Each level is found by its own
	/// bisection on the customer's size around <see cref="Search"/>, which at each size looks only for that level's
	/// schedule. The levels are searched
	/// from H down to F with the same options and budget, and each search starts from the pool and hard days of the one
	/// before. So a coarser level is searched at least as hard as a finer one and from every configuration found for it.
	/// A schedule for a level is one for every finer level, so every call raises the lower end of each level it finds a
	/// schedule for. All levels start from the normal configuration's exact capacity over the year.
	/// </summary>
	public class Levels
	{
		/// <summary>The levels, coarse to fine</summary>
		public static readonly string[] Names = { "F", "S2", "H" };

		readonly Grid G;
		readonly Loads L;
		readonly Region Reg;
		readonly bool[] Start;
		readonly SearchOptions O;
		readonly BatchFlow Flow;
		/// <summary>Relative width at which a bisection stops</summary>
		public const double RelTol = 0.004;
		/// <summary>Sizes above this (MW) are not tried</summary>
		public double XMax = 40;
		/// <summary>Search calls per level</summary>
		public int MaxCalls = 16;
		/// <summary>The results per level</summary>
		public readonly Dictionary<string, LevelResult> Result = Names.ToDictionary(n => n, n => new LevelResult { Name = n });
		/// <summary>The normal configuration's capacity over the year (MW)</summary>
		public double NormalCapacity;
		/// <summary>One row per search call: level searched, size, the levels found, flows</summary>
		public readonly List<(string level, double size, string[] found, long flows)> Calls = new List<(string, double, string[], long)>();
		/// <summary>Log</summary>
		public Action<string> Log = _ => { };

		List<bool[]> _pool = new List<bool[]>();
		List<bool[]> _normal = new List<bool[]>();
		List<int> _hard = new List<int>();

		/// <summary>Constructor</summary>
		public Levels(Grid g, Loads loads, Region region, bool[] start, SearchOptions options)
		{
			G = g; L = loads; Reg = region; Start = start; O = options;
			Flow = new BatchFlow(g, loads);
		}

		/// <summary>Power flows used</summary>
		public long Flows => Flow.Flows;

		/// <summary>Runs the protocol</summary>
		public void Run(bool hasPv)
		{
			var cap = new Capacity(G, L, Reg, Enumerable.Range(0, L.T).ToArray(), hasPv);
			NormalCapacity = Math.Max(0.0, cap.GroupMin(Start, new[] { Enumerable.Range(0, L.T).ToArray() })[0]);
			foreach (var r in Result.Values)
			{
				r.Size = NormalCapacity;
				r.Schedule = new LevelSchedule { Name = r.Name, Feasible = true, Schedule = new int[L.T], LossMwh = double.NaN };
				r.Configs = new Dictionary<int, bool[]> { [0] = Start };
			}
			Log($"normal configuration {NormalCapacity:F4} MW");
			double prev = double.NaN;
			foreach (var name in Names.Reverse())
			{
				var r = Result[name];
				int calls = 0;
				double x = !double.IsNaN(prev) && prev > r.Size ? prev : Grow(r.Size);
				while (calls < MaxCalls && x <= XMax)
				{
					var found = Call(name, x);
					calls++;
					if (!found.Contains(name)) r.Upper = Math.Min(r.Upper, x);
					if (r.Upper <= r.Size * (1 + RelTol) + 1e-4) break;
					x = double.IsInfinity(r.Upper) ? Grow(r.Size) : (r.Size > 0 ? Math.Sqrt(r.Size * r.Upper) : r.Upper / 2);
				}
				prev = r.Size;
				Log($"{name} {r.Size:F4} MW (upper {r.Upper:F4}) after {calls} calls");
			}
		}

		static double Grow(double x) => Math.Max(1.5 * x, x + 0.02);

		/// <summary>One search at size x for the level's schedule. Returns the levels for which it found a schedule.</summary>
		string[] Call(string level, double x)
		{
			long f0 = Flow.Flows;
			var o = new SearchOptions
			{
				HardPerConfig = O.HardPerConfig, HardCap = O.HardCap,
				AddPerRound = O.AddPerRound, MaxRounds = O.MaxRounds, ClimbSteps = O.ClimbSteps, Restarts = O.Restarts,
				Screen = O.Screen, Top = O.Top, PairTop = O.PairTop, Budget = O.Budget, Levels = new HashSet<string> { level },
			};
			var s = new Search(G, Flow, Reg, L.T, x, Start, o) { Log = m => Log($"  [{level} {x:F4}] {m}") };
			foreach (var open in _pool) { var c = s.Add(open, "warm"); if (c != null) c.Keep = true; }
			s.Run(_normal.Select(open => s.Add(open, "warm")).Where(c => c != null), _hard);
			var found = Names.Where(n => s.Levels.TryGetValue(n, out var l) && l.Feasible).ToArray();
			// a schedule of a level is one of every finer level
			for (int i = 0; i < Names.Length; i++)
			{
				var r = Result[Names[i]];
				var src = Names.Take(i + 1).Where(found.Contains).Select(n => s.Levels[n]).OrderBy(l => l.Actions).FirstOrDefault();
				if (src == null || x <= r.Size) continue;
				r.Size = x;
				r.Schedule = src;
				r.Configs = src.Schedule.Distinct().ToDictionary(i2 => i2, i2 => s.Pool[i2].Open);
			}
			// the pool passed on: kept configurations, the normal set and those of the schedules
			foreach (var l in s.Levels.Values.Where(l => l.Feasible)) foreach (int i in l.Schedule.Distinct()) s.Pool[i].Keep = true;
			foreach (var c in s.Normal) c.Keep = true;
			_pool = s.Pool.Where(c => c.Keep).Select(c => c.Open).ToList();
			_normal = s.Normal.Select(c => c.Open).ToList();
			_hard = s.Hard.ToList();
			Calls.Add((level, x, found, Flow.Flows - f0));
			Log($"{level} at {x:F4}: found {string.Join(",", found)}, pool {_pool.Count}, hard {_hard.Count}, {Flow.Flows - f0} flows");
			return found;
		}

		/// <summary>Hours in which the level's schedule violates a limit, with the customer at its size or off, evaluated
		/// again with a fresh flow</summary>
		public int Violated(string level)
		{
			var r = Result[level];
			if (r.Schedule == null) return 0;
			var flow = new BatchFlow(G, L);
			int bad = 0;
			foreach (var kv in r.Configs)
			{
				var tree = Tree.Build(G, kv.Value);
				var hours = Enumerable.Range(0, L.T).Where(t => r.Schedule.Schedule[t] == kv.Key).ToList();
				var a = new PeriodMeasure[hours.Count]; var b = new PeriodMeasure[hours.Count];
				flow.Evaluate(tree, hours, r.Size, a, null, Reg);
				flow.Evaluate(tree, hours, 0.0, b, null, Reg);
				bad += Enumerable.Range(0, hours.Count).Count(i => !a[i].Fits || !b[i].Fits);
			}
			return bad;
		}
	}
}
