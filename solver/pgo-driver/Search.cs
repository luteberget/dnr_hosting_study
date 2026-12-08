using System;
using System.Collections.Generic;
using System.Linq;

namespace PgoDriver
{
	/// <summary>Options of <see cref="Search"/></summary>
	public class SearchOptions
	{
		/// <summary>Hard days per screened configuration, and their total</summary>
		public int HardPerConfig = 20, HardCap = 80;
		/// <summary>Days added to the hard set per confirmation round</summary>
		public int AddPerRound = 12;
		/// <summary>Rounds of search and year confirmation</summary>
		public int MaxRounds = 4;
		/// <summary>Climb steps, restarts, screened hours, candidates evaluated in full per step, single moves combined in pairs</summary>
		public int ClimbSteps = 6, Restarts = 2, Screen = 12, Top = 4, PairTop = 30;
		/// <summary>Power flows the searches may use (one flow is one configuration in one hour). The confirmation always runs.</summary>
		public long Budget = 2_000_000;
		/// <summary>The levels whose schedules are searched for (F, S2, H). Every level is evaluated with the pool.</summary>
		public HashSet<string> Levels = new HashSet<string> { "F", "S2", "H" };
	}

	/// <summary>A configuration of the pool with its measures at the search's size</summary>
	public class Config
	{
		/// <summary>Open flags and key</summary>
		public bool[] Open; public string Key;
		/// <summary>The radial tree</summary>
		public Tree Tree;
		/// <summary>Measures per hour at the size, valid where Known. Viol includes the customer off case.</summary>
		public PeriodMeasure[] M; public bool[] Known;
		/// <summary>Fits with the customer off: 0 unknown, 1 yes, -1 no</summary>
		public sbyte[] Zero;
		/// <summary>Where it came from</summary>
		public string Origin;
		/// <summary>Index in the pool</summary>
		public int Index;
		/// <summary>Kept in the pool passed on: the start, warm configurations, search results (not climb candidates)</summary>
		public bool Keep;
		/// <summary>Made by the minimal change polish of a block configuration</summary>
		public bool Polished;
	}

	/// <summary>The schedule of one level at the search's size</summary>
	public class LevelSchedule
	{
		/// <summary>Level name</summary>
		public string Name;
		/// <summary>A schedule meets every limit in every hour of the year</summary>
		public bool Feasible;
		/// <summary>Switch actions a year (cyclic) and configuration changes</summary>
		public int Actions, Changes;
		/// <summary>Losses of the schedule (MWh)</summary>
		public double LossMwh;
		/// <summary>Pool index per hour (null if infeasible)</summary>
		public int[] Schedule;
		/// <summary>Blocks (first day, last day inclusive, pool index) of F and S2</summary>
		public List<(int from, int to, int cfg)> Blocks;
		/// <summary>Days or hours without a configuration</summary>
		public int Uncovered;
	}

	/// <summary>
	/// The planner at one customer size (a port of PGO+, plan 12 of the multi-period paper). Given the grid, the loads of
	/// the year, the customer at its size and the normal configuration, it builds a pool of configurations and decides for
	/// each level (F one configuration, S2 two cyclic blocks of days, H one configuration per hour)
	/// whether a schedule from the pool meets every limit in every hour, with the customer at its size and with it off. Of
	/// those schedules it takes the one with the fewest switch actions, then the least losses. The steps are:
	/// <list type="number">
	/// <item>Hard days. The normal and the warm configurations on every hour; the days where they violate most.</item>
	/// <item>Pool search. Feasibility first one-swap climbs on the hardest hours of a target (a set of hours), restarts,
	/// two-swap moves, then minimal change: every swap that the target does not need is undone.</item>
	/// <item>Block covers. The cycle of days covered by the fewest blocks, each good for one configuration.</item>
	/// <item>Schedule. Dynamic programming over days or hours, fewest actions first, then losses.</item>
	/// <item>Confirmation. The chosen configurations on every hour of the year. Days that break a level join the hard
	/// days and the search repeats.</item>
	/// </list>
	/// It knows nothing about feeders or normally open points. <see cref="Levels"/> finds the largest size per level.
	/// </summary>
	public class Search
	{
		readonly Grid G;
		readonly BatchFlow Flow;
		readonly Region Reg;
		readonly double Size;
		readonly SearchOptions O;
		readonly int T, ND;
		const int H = 24;
		readonly long _flows0;
		/// <summary>The pool</summary>
		public readonly List<Config> Pool = new List<Config>();
		readonly Dictionary<string, Config> _byKey = new Dictionary<string, Config>();
		/// <summary>The normal configuration</summary>
		public Config Start;
		/// <summary>Hard days</summary>
		public SortedSet<int> Hard = new SortedSet<int>();
		/// <summary>Configurations of the last year confirmation</summary>
		public List<Config> Normal = new List<Config>();
		/// <summary>The levels after the last confirmation</summary>
		public Dictionary<string, LevelSchedule> Levels = new Dictionary<string, LevelSchedule>();
		/// <summary>Searches made per kind</summary>
		public Dictionary<string, int> Searches = new Dictionary<string, int>();
		/// <summary>Log</summary>
		public Action<string> Log = _ => { };

		/// <summary>Constructor. The flow (shared between searches) counts the budget.</summary>
		public Search(Grid g, BatchFlow flow, Region region, int periods, double size, bool[] start, SearchOptions options)
		{
			G = g; Flow = flow; Reg = region; Size = size; O = options;
			T = periods; ND = T / H;
			_flows0 = flow.Flows;
			Start = Add(start, "start") ?? throw new ArgumentException("the start configuration is not radial");
			Start.Keep = true;
		}

		/// <summary>Power flows used so far</summary>
		public long Flows => Flow.Flows - _flows0;

		List<Config> Kept => Pool.Where(c => c.Keep).ToList();
		bool BudgetLeft => Flows < O.Budget;
		void Searched(string kind) => Searches[kind] = Searches.TryGetValue(kind, out var n) ? n + 1 : 1;

		// ------------------------------------------------------------------ pool and evaluation
		/// <summary>Adds a configuration to the pool or returns the pooled copy. Null if not radial or if it leaves a bus
		/// unsupplied that the start supplies.</summary>
		public Config Add(bool[] open, string origin)
		{
			string key = G.Key(open);
			if (_byKey.TryGetValue(key, out var c)) return c;
			var tree = Tree.Build(G, open);
			if (tree == null || (Start != null && tree.ReachedCount < Start.Tree.ReachedCount)) return null;
			c = new Config { Open = (bool[])open.Clone(), Key = key, Tree = tree, M = new PeriodMeasure[T], Known = new bool[T], Zero = new sbyte[T], Origin = origin, Index = Pool.Count };
			Pool.Add(c); _byKey[key] = c;
			return c;
		}

		/// <summary>Measures in the given hours, with the customer at its size and with it off. An hour counts only if both
		/// fit, and the violation of the customer off case is added to the search objective.</summary>
		public void Ensure(Config c, IList<int> hours)
		{
			var need = hours.Where(t => !c.Known[t]).ToList();
			if (need.Count == 0) return;
			var res = new PeriodMeasure[need.Count];
			Flow.Evaluate(c.Tree, need, Size, res, null, Reg);
			for (int i = 0; i < need.Count; i++) { c.M[need[i]] = res[i]; c.Known[need[i]] = true; }
			if (Size == 0) return;
			var res0 = new PeriodMeasure[need.Count];
			Flow.Evaluate(c.Tree, need, 0.0, res0, null, Reg);
			for (int i = 0; i < need.Count; i++)
			{
				int t = need[i];
				c.Zero[t] = (sbyte)(res0[i].Fits ? 1 : -1);
				if (!res0[i].Fits) { c.M[t].Viol += Math.Max(res0[i].Viol, 1e-6); c.M[t].Soft += res0[i].Soft; }
			}
		}

		/// <summary>Fits in hour t, with the customer at its size and off (after Ensure)</summary>
		public bool Fits(Config c, int t) => c.Known[t] && c.M[t].Fits && (Size == 0 || c.Zero[t] == 1);

		static int[] Hours(IEnumerable<int> days) => days.SelectMany(d => Enumerable.Range(d * H, H)).ToArray();

		/// <summary>Violation and soft penalty summed over the hours</summary>
		public (double viol, double soft) Score(Config c, IList<int> hours)
		{
			Ensure(c, hours);
			double v = 0, s = 0;
			foreach (int t in hours) { v += c.M[t].Viol; s += c.M[t].Soft; }
			return (v, s);
		}

		static bool Better((double viol, double soft) a, (double viol, double soft) b)
			=> a.viol < b.viol - 1e-9 || (Math.Abs(a.viol - b.viol) <= 1e-9 && a.soft < b.soft - 1e-9);

		/// <summary>Order of scores for sorting, by violation and then soft penalty, with NaN last. It is a total order.
		/// The tolerance of Better makes near-equal scores equal, which is not transitive, and a sort by it can fail.</summary>
		static int ByScore((double viol, double soft) a, (double viol, double soft) b)
		{
			int c = SortKey(a.viol).CompareTo(SortKey(b.viol));
			return c != 0 ? c : SortKey(a.soft).CompareTo(SortKey(b.soft));
		}

		static double SortKey(double x) => double.IsNaN(x) ? double.PositiveInfinity : x;

		/// <summary>Score of a tree that is not pooled (the customer at its size only)</summary>
		(double viol, double soft) Transient(Tree t, IList<int> hours)
		{
			var res = new PeriodMeasure[hours.Count];
			Flow.Evaluate(t, hours, Size, res, null, Reg);
			double v = 0, s = 0;
			foreach (var m in res) { v += m.Viol; s += m.Soft; }
			return (v, s);
		}

		Tree TreeOf(bool[] open)
		{
			if (_byKey.TryGetValue(G.Key(open), out var pc)) return pc.Tree;
			var tr = Tree.Build(G, open);
			return tr == null || tr.ReachedCount < Start.Tree.ReachedCount ? null : tr;
		}

		// ------------------------------------------------------------------ pool search
		/// <summary>One-swap moves: close an open switch and open a switch on the cycle (or provider path) it closes</summary>
		List<(int close, int open)> Moves(Config c)
		{
			var res = new List<(int, int)>();
			foreach (int e in G.SwitchLines)
			{
				if (!c.Open[e]) continue;
				foreach (int f in c.Tree.CycleOf(G, e))
					if (G.Switchable[f] && f != e) res.Add((e, f));
			}
			return res;
		}

		static bool[] Apply(bool[] open, params (int close, int open)[] moves)
		{
			var o = (bool[])open.Clone();
			foreach (var (cl, op) in moves) { o[cl] = false; o[op] = true; }
			return o;
		}

		/// <summary>The hours of the target where c violates most</summary>
		int[] ScreenHours(Config c, IList<int> target)
		{
			Ensure(c, target);
			return target.OrderByDescending(t => c.M[t].Viol).ThenByDescending(t => c.M[t].Soft).Take(O.Screen).ToArray();
		}

		/// <summary>The one-swap moves of c ranked by their score on the screened hours</summary>
		List<((int, int) move, (double viol, double soft) sc)> RankMoves(Config c, int[] screen)
		{
			var res = new List<((int, int), (double, double))>();
			foreach (var mv in Moves(c))
			{
				var tr = TreeOf(Apply(c.Open, mv));
				if (tr != null) res.Add((mv, Transient(tr, screen)));
			}
			res.Sort((a, b) => ByScore(a.Item2, b.Item2));
			return res;
		}

		/// <summary>Steepest descent with one-swap moves: the best ranked moves are evaluated on the whole target</summary>
		Config Climb(Config start, IList<int> target, string origin)
		{
			var cur = start;
			var sc = Score(cur, target);
			for (int step = 0; step < O.ClimbSteps && BudgetLeft && sc.viol > 1e-12; step++)
			{
				var screen = ScreenHours(cur, target);
				var curScreen = Score(cur, screen);
				Config best = null; var bs = sc;
				foreach (var x in RankMoves(cur, screen).Where(x => Better(x.sc, curScreen)).Take(O.Top))
				{
					var nc = Add(Apply(cur.Open, x.move), origin);
					if (nc == null) continue;
					var s2 = Score(nc, target);
					if (Better(s2, bs)) { best = nc; bs = s2; }
				}
				if (best == null) break;
				cur = best; sc = bs;
			}
			return cur;
		}

		/// <summary>Pairs of the best single moves of b</summary>
		Config TwoSwap(Config b, IList<int> target, string origin)
		{
			var screen = ScreenHours(b, target);
			var single = RankMoves(b, screen).Take(O.PairTop).Select(x => x.move).ToList();
			var cand = new List<(bool[] open, (double, double) sc)>();
			var seen = new HashSet<string>();
			for (int i = 0; i < single.Count && BudgetLeft; i++)
				for (int j = i + 1; j < single.Count; j++)
				{
					var (c1, o1) = single[i]; var (c2, o2) = single[j];
					if (c1 == c2 || o1 == o2 || c1 == o2 || c2 == o1) continue;
					var o = Apply(b.Open, single[i], single[j]);
					if (!seen.Add(G.Key(o))) continue;
					var tr = TreeOf(o);
					if (tr != null) cand.Add((o, Transient(tr, screen)));
				}
			cand.Sort((a, c) => ByScore(a.sc, c.sc));
			Config best = b; var bs = Score(b, target);
			foreach (var (o, _) in cand.Take(O.Top))
			{
				var nc = Add(o, origin);
				if (nc == null) continue;
				var s2 = Score(nc, target);
				if (Better(s2, bs)) { best = nc; bs = s2; }
			}
			return best;
		}

		/// <summary>Minimal change: swaps of c toward b as long as the target's violation does not grow</summary>
		Config Minimal(Config c, Config b, IList<int> target, string origin)
		{
			if (b == null || c == b) return c;
			var sc = Score(c, target);
			bool improved = true;
			while (improved && Flows < O.Budget * 1.1)
			{
				improved = false;
				foreach (int e in G.SwitchLines)
				{
					if (!c.Open[e] || b.Open[e]) continue;
					foreach (int f in c.Tree.CycleOf(G, e))
					{
						if (!G.Switchable[f] || !b.Open[f] || c.Open[f]) continue;
						var nc = Add(Apply(c.Open, (e, f)), origin + "+min");
						if (nc == null) continue;
						var s2 = Score(nc, target);
						if (s2.viol <= sc.viol + 1e-9) { c = nc; sc = s2; improved = true; break; }
					}
					if (improved) break;
				}
			}
			return c;
		}

		Comparer<Config> On(IList<int> hours) => Comparer<Config>.Create((a, b) => ByScore(Score(a, hours), Score(b, hours)));

		/// <summary>The best configuration found for the target hours: climbs from the starts, restarts from the pool, two-swap
		/// moves, and minimal change toward <paramref name="minimalBase"/></summary>
		public Config Find(IList<int> target, IEnumerable<Config> starts, Config minimalBase, string origin)
		{
			var st = starts.Where(x => x != null).Distinct().ToList();
			var ends = st.Select(s => Climb(s, target, origin)).ToList();
			var best = ends.OrderBy(c => c, On(target)).First();
			if (Score(best, target).viol > 1e-12 && O.Restarts > 0 && BudgetLeft)
			{
				var screen = ScreenHours(best, target);
				foreach (var r in Pool.Where(c => !st.Contains(c) && !ends.Contains(c)).OrderBy(c => c, On(screen)).Take(O.Restarts).ToList())
				{
					var e = Climb(r, target, origin);
					if (Better(Score(e, target), Score(best, target))) best = e;
				}
			}
			if (Score(best, target).viol > 1e-12 && BudgetLeft)
			{
				var b2 = TwoSwap(best, target, origin + "+2s");
				if (b2 != best) best = Climb(b2, target, origin + "+2s");
			}
			if (minimalBase != null)
				best = Minimal(best, minimalBase, target, origin);
			best.Keep = true;
			return best;
		}

		// ------------------------------------------------------------------ block covers
		/// <summary>The fewest cyclic arcs over positions 0..n-1, each good on all of it for one configuration (good[c][pos]).
		/// Returns the arcs (start, length, configuration), or null if a position has no good configuration.</summary>
		public static List<(int start, int len, int cfg)> MinCover(bool[][] good, int n)
		{
			int C = good.Length;
			if (n == 0) return new List<(int, int, int)>();
			var reach = new int[n]; var arg = new int[n];
			for (int c = 0; c < C; c++)
			{
				var run = new int[2 * n + 1];
				for (int i = 2 * n - 1; i >= 0; i--) run[i] = good[c][i % n] ? run[i + 1] + 1 : 0;
				for (int i = 0; i < n; i++)
				{
					int r = Math.Min(run[i], n);
					if (r > reach[i]) { reach[i] = r; arg[i] = c; }
				}
			}
			if (reach.Any(r => r == 0)) return null;
			List<(int, int, int)> best = null;
			for (int i = 0; i < n; i++)
			{
				int cov = 0; var arcs = new List<(int, int, int)>();
				while (cov < n && arcs.Count < (best?.Count ?? int.MaxValue))
				{
					int p = (i + cov) % n;
					int L = Math.Min(reach[p], n - cov);
					arcs.Add((p, L, arg[p]));
					cov += L;
				}
				if (cov >= n && (best == null || arcs.Count < best.Count)) best = arcs;
				if (best != null && best.Count == 1) break;
			}
			return best;
		}

		/// <summary>Per configuration and position: fits in every hour of the day</summary>
		bool[][] DayGood(IList<Config> cfgs, IList<int> days)
		{
			var res = new bool[cfgs.Count][];
			for (int c = 0; c < cfgs.Count; c++)
			{
				Ensure(cfgs[c], Hours(days));
				res[c] = days.Select(d => Enumerable.Range(0, H).All(h => Fits(cfgs[c], d * H + h))).ToArray();
			}
			return res;
		}

		/// <summary>For every arc a configuration good on all of it, with the fewest cyclic actions (exhaustive when small)</summary>
		List<(int start, int len, int cfg)> RefineArcs(List<(int start, int len, int cfg)> arcs, bool[][] good, int n, List<Config> cfgs)
		{
			if (arcs.Count <= 1) return arcs;
			var cands = arcs.Select(a => Enumerable.Range(0, good.Length).Where(c => Enumerable.Range(0, a.len).All(j => good[c][(a.start + j) % n])).Take(12).ToList()).ToList();
			if (cands.Aggregate(1L, (x, c) => x * Math.Max(1, c.Count)) > 200000) return arcs;
			int[] best = null; int bestCost = int.MaxValue;
			var cur = new int[arcs.Count];
			void Rec(int i)
			{
				if (i == arcs.Count)
				{
					int cost = 0;
					for (int k = 0; k < cur.Length; k++) cost += G.Actions(cfgs[cur[k]].Open, cfgs[cur[(k + 1) % cur.Length]].Open);
					if (cost < bestCost) { bestCost = cost; best = (int[])cur.Clone(); }
					return;
				}
				foreach (int c in cands[i]) { cur[i] = c; Rec(i + 1); }
			}
			Rec(0);
			return best == null ? arcs : arcs.Select((a, i) => (a.start, a.len, best[i])).ToList();
		}

		List<Config> _screen = new List<Config>();

		// ------------------------------------------------------------------ the levels at this size
		/// <summary>Hard days: per screened configuration the days where it violates most, the days where the best of them
		/// violates most, and the warm hard days, at most <see cref="SearchOptions.HardCap"/> in all</summary>
		void ScreenHardDays(IEnumerable<Config> screenCfgs, IEnumerable<int> warmHard)
		{
			var all = Enumerable.Range(0, ND * H).ToList();
			var cfgs = screenCfgs.Where(c => c != null).Distinct().ToList();
			_screen = cfgs;
			var dayViol = new double[cfgs.Count][];
			for (int i = 0; i < cfgs.Count; i++)
			{
				Ensure(cfgs[i], all);
				dayViol[i] = new double[ND];
				for (int t = 0; t < ND * H; t++)
					if (!Fits(cfgs[i], t)) dayViol[i][t / H] += Math.Max(cfgs[i].M[t].Viol, 1e-6);
			}
			var set = new HashSet<int>();
			foreach (var dv in dayViol)
				foreach (int d in Enumerable.Range(0, ND).Where(d => dv[d] > 0).OrderByDescending(d => dv[d]).Take(O.HardPerConfig)) set.Add(d);
			var minV = Enumerable.Range(0, ND).Select(d => dayViol.Min(dv => dv[d])).ToArray();
			foreach (int d in Enumerable.Range(0, ND).Where(d => minV[d] > 0).OrderByDescending(d => minV[d]).Take(O.HardPerConfig)) set.Add(d);
			foreach (int d in warmHard) if (d >= 0 && d < ND) set.Add(d);
			var worst = Enumerable.Range(0, ND).Select(d => dayViol.Max(dv => dv[d])).ToArray();
			foreach (int d in set.OrderByDescending(d => worst[d]).Take(O.HardCap)) Hard.Add(d);
			Log($"{Hard.Count} hard days from {cfgs.Count} screened configurations");
		}

		bool Want(string level) => O.Levels.Contains(level) && BudgetLeft;

		/// <summary>The searches of one round on the hard days, for the wanted levels</summary>
		void SearchRound()
		{
			var days = Hard.ToList();
			var hp = Hours(days);
			var K = Kept;
			var good = DayGood(K, days);
			if (Want("F"))
			{
				good = DayGood(K = Kept, days);
				if (!Enumerable.Range(0, K.Count).Any(c => good[c].All(x => x)))
				{
					var starts = new List<Config> { Start };
					starts.AddRange(K.Where(c => c != Start).OrderBy(c => Score(c, hp).viol).Take(2));
					Find(hp, starts, Start, "F");
					Searched("F");
				}
			}
			// S2: blocks of hard days, each good for one configuration, at most two
			const int k = 2;
			const string name = "S2";
			for (int iter = 0; iter < 2 && Want(name); iter++)
			{
				good = DayGood(K = Kept, days);
				var cov = MinCover(good, days.Count);
				if (cov != null && cov.Count <= k) break;
				List<List<int>> blocks;
				if (cov == null)
					// a hard day without a good configuration: k equal blocks of the hard days
					blocks = Enumerable.Range(0, k).Select(b => Enumerable.Range(0, days.Count).Where(i => i * k / days.Count == b).ToList()).Where(b => b.Count > 0).ToList();
				else
				{
					// merge the shortest neighboring arcs of the fewest-arc cover until k remain
					blocks = cov.Select(a => Enumerable.Range(0, a.len).Select(j => (a.start + j) % days.Count).ToList()).ToList();
					while (blocks.Count > k)
					{
						int bi = 0, bl = int.MaxValue;
						for (int i = 0; i < blocks.Count; i++)
						{
							int l = blocks[i].Count + blocks[(i + 1) % blocks.Count].Count;
							if (l < bl) { bl = l; bi = i; }
						}
						int j2 = (bi + 1) % blocks.Count;
						blocks[bi].AddRange(blocks[j2]);
						blocks.RemoveAt(j2);
					}
				}
				foreach (var blk in blocks)
				{
					if (!Want(name)) break;
					if (Enumerable.Range(0, good.Length).Any(c => blk.All(i => good[c][i]))) continue;
					var bh = Hours(blk.Select(i => days[i]));
					var starts = new List<Config> { Start };
					starts.AddRange(K.Where(c => c != Start).OrderBy(c => Score(c, bh).viol).Take(2));
					Find(bh, starts, Start, name);
					Searched(name);
				}
			}
			// polish: each configuration of the fewest-arc cover is moved back toward the start as far as its block's hard
			// days allow, so that the block schedules switch few lines
			if (BudgetLeft && (Want("F") || Want("S2")))
			{
				good = DayGood(K = Kept, days);
				var cov = MinCover(good, days.Count);
				if (cov != null)
					foreach (var a in cov)
					{
						var c = K[a.cfg];
						if (c == Start) continue;
						var bh = Hours(Enumerable.Range(0, a.len).Select(j => days[(a.start + j) % days.Count]));
						var pc = Minimal(c, Start, bh, "polish");
						if (pc != c) { pc.Polished = true; pc.Keep = true; }
					}
			}
			if (!Want("H")) return;
			// H: one configuration for every hard hour the start does not cover, then per day the hours without a good
			// configuration, then single hours
			K = Kept;
			Ensure(Start, hp);
			var offH = hp.Where(t => !Fits(Start, t)).ToList();
			foreach (var c in K) Ensure(c, offH);
			if (offH.Count > 1 && !K.Any(c => offH.All(t => Fits(c, t))))
			{
				Find(offH, new[] { K.OrderBy(c => Score(c, offH).viol).First(), Start }, Start, "Hjoint");
				Searched("H");
			}
			for (int i = 0; i < days.Count && Want("H"); i++)
			{
				var dh = Hours(new[] { days[i] });
				K = Kept;
				foreach (var c in K) Ensure(c, dh);
				var unc = dh.Where(t => !K.Any(c => Fits(c, t))).ToList();
				if (unc.Count == 0) continue;
				var dayBest = K.OrderBy(c => dh.Count(t => !Fits(c, t))).ThenBy(c => Score(c, dh).viol).First();
				Find(unc, new[] { K.OrderBy(c => Score(c, unc).viol).First(), dayBest }, dayBest, "H");
				Searched("H");
				K = Kept;
				foreach (var c in K) Ensure(c, unc);
				foreach (int t in unc.Where(t => !K.Any(c => Fits(c, t))).ToList())
				{
					if (!Want("H")) break;
					Find(new[] { t }, new[] { K.OrderBy(c => Score(c, new[] { t }).viol).First(), dayBest }, dayBest, "H");
					Searched("H");
					K = Kept;
					foreach (var c in K) Ensure(c, new[] { t });
				}
			}
		}

		/// <summary>The levels on the whole year: the normal set (start, configurations good on every hard day, cover and
		/// polished configurations) on every hour, and the rest of the kept pool on the days the normal set does not cover.
		/// Returns the days that break a level that held on the hard days.</summary>
		HashSet<int> Confirm()
		{
			var days = Hard.ToList();
			var hp = Hours(days);
			var all = Enumerable.Range(0, ND * H).ToList();
			var K = Kept;
			var good = DayGood(K, days);
			var normal = new List<Config> { Start };
			normal.AddRange(Enumerable.Range(0, K.Count).Where(c => good[c].All(x => x)).Select(c => K[c]).OrderBy(c => Score(c, hp).soft).Take(3));
			var hcov = MinCover(good, days.Count);
			if (hcov != null) normal.AddRange(hcov.Select(a => K[a.cfg]).Distinct().Take(6));
			normal.AddRange(K.Where(c => c.Polished).Reverse().Take(6));
			normal.AddRange(_screen.Take(8));
			normal = normal.Distinct().Take(20).ToList();
			foreach (var c in normal) Ensure(c, all);
			var yd = Enumerable.Range(0, ND).ToList();
			var ygood = DayGood(normal, yd);
			var newHard = new HashSet<int>();
			// F and S2: the fewest-arc cover of the year by the normal set
			foreach (var (name, k) in new[] { ("F", 1), ("S2", 2) })
			{
				var cov = MinCover(ygood, ND);
				var lev = new LevelSchedule { Name = name };
				if (cov != null && cov.Count <= k)
				{
					cov = RefineArcs(cov, ygood, ND, normal);
					lev.Feasible = true;
					lev.Blocks = cov.Select(a => (a.start, (a.start + a.len - 1) % ND, normal[a.cfg].Index)).ToList();
					lev.Schedule = new int[ND * H];
					foreach (var a in cov) for (int j = 0; j < a.len; j++) for (int h = 0; h < H; h++) lev.Schedule[((a.start + j) % ND) * H + h] = normal[a.cfg].Index;
					var seq = cov.Select(a => normal[a.cfg]).ToList();
					for (int i = 0; i < seq.Count && seq.Count > 1; i++)
					{
						int a1 = G.Actions(seq[i].Open, seq[(i + 1) % seq.Count].Open);
						lev.Actions += a1; if (a1 > 0) lev.Changes++;
					}
					lev.LossMwh = all.Sum(t => Pool[lev.Schedule[t]].M[t].Loss);
				}
				else
				{
					// the days of the year that break the hard-day cover's configurations
					if (hcov != null && hcov.Count <= k)
						foreach (var a in hcov)
						{
							var c = K[a.cfg];
							int first = days[a.start], last = days[(a.start + a.len - 1) % days.Count];
							int span = a.len == days.Count ? ND : ((last - first) % ND + ND) % ND + 1;
							foreach (int d in Enumerable.Range(0, span).Select(j => (first + j) % ND).Where(d => !Enumerable.Range(0, H).All(h => Fits(c, d * H + h)))
								.OrderByDescending(d => Enumerable.Range(0, H).Sum(h => c.M[d * H + h].Viol)).Take(O.AddPerRound))
								newHard.Add(d);
						}
					lev.Uncovered = cov == null ? ND : cov.Count;
				}
				Levels[name] = lev;
			}
			// H. If a hard hour has no configuration at all, H fails at this size.
			foreach (var c in K) Ensure(c, hp);
			Normal = normal;
			if (!hp.All(t => K.Any(c => Fits(c, t))))
			{
				Levels["H"] = new LevelSchedule { Name = "H", Uncovered = -2 };
				newHard.ExceptWith(Hard);
				return newHard;
			}
			var extra = K.Where(c => !normal.Contains(c)).ToList();
			var badDays = yd.Where(d => !ygood.Any(r => r[d]) || Enumerable.Range(0, H).Any(h => !normal.Any(c => Fits(c, d * H + h)))).ToList();
			var eh = Hours(badDays);
			foreach (var c in extra) Ensure(c, eh);
			var cfgs = normal.Concat(extra.Where(c => eh.Any(t => Fits(c, t)))).ToList();
			var feas = cfgs.Select(c => all.Select(t => Fits(c, t)).ToArray()).ToArray();
			var unH = all.Where(t => !feas.Any(f => f[t])).ToList();
			Levels["H"] = Dp("H", cfgs, feas, ND * H, unH.Count);
			foreach (int d in unH.Select(t => t / H).Distinct().Where(d => !Hard.Contains(d)).Take(2 * O.AddPerRound)) newHard.Add(d);
			newHard.ExceptWith(Hard);
			return newHard;
		}

		/// <summary>Schedule by dynamic programming over the n hours: fewest cyclic switch actions, then least losses</summary>
		LevelSchedule Dp(string name, List<Config> cfgs, bool[][] feas, int n, int uncovered)
		{
			var lev = new LevelSchedule { Name = name, Uncovered = uncovered };
			if (uncovered > 0) return lev;
			int C = cfgs.Count;
			var act = new int[C, C];
			for (int a = 0; a < C; a++) for (int b = 0; b < C; b++) act[a, b] = G.Actions(cfgs[a].Open, cfgs[b].Open);
			const double BIG = 1e7;     // MWh per action: actions first, then losses
			double Loss(int c, int i) => cfgs[c].M[i].Loss;
			double bestTotal = double.PositiveInfinity; int[] bestSched = null;
			foreach (int s in Enumerable.Range(0, C).Where(c => feas[c][0]))
			{
				var cost = new double[C];
				var back = new int[n, C];
				for (int c = 0; c < C; c++) cost[c] = c == s ? Loss(c, 0) : double.PositiveInfinity;
				for (int i = 1; i < n; i++)
				{
					var nx = new double[C];
					for (int b = 0; b < C; b++)
					{
						if (!feas[b][i]) { nx[b] = double.PositiveInfinity; continue; }
						double bv = double.PositiveInfinity; int ba = -1;
						for (int a = 0; a < C; a++)
						{
							if (double.IsPositiveInfinity(cost[a])) continue;
							double v = cost[a] + BIG * act[a, b];
							if (v < bv) { bv = v; ba = a; }
						}
						nx[b] = bv + (ba >= 0 ? Loss(b, i) : 0);
						back[i, b] = ba;
					}
					cost = nx;
				}
				for (int c = 0; c < C; c++)
				{
					if (double.IsPositiveInfinity(cost[c])) continue;
					double tot = cost[c] + BIG * act[c, s];
					if (tot < bestTotal)
					{
						bestTotal = tot;
						var sch = new int[n]; sch[n - 1] = c;
						for (int i = n - 1; i > 0; i--) sch[i - 1] = back[i, sch[i]];
						bestSched = sch;
					}
				}
			}
			if (bestSched == null) { lev.Uncovered = -1; return lev; }
			lev.Feasible = true;
			lev.Schedule = bestSched.Select(i => cfgs[i].Index).ToArray();
			for (int i = 0; i < n; i++)
			{
				int a = act[bestSched[i], bestSched[(i + 1) % n]];
				lev.Actions += a; if (a > 0) lev.Changes++;
				lev.LossMwh += Loss(bestSched[i], i);
			}
			return lev;
		}

		/// <summary>The planning run at this size: hard days, then rounds of search and confirmation, then a polish of the H
		/// schedule (each configuration other than the most used one moved toward it as far as its hours allow)</summary>
		public void Run(IEnumerable<Config> screenCfgs, IEnumerable<int> warmHard)
		{
			ScreenHardDays(new[] { Start }.Concat(screenCfgs), warmHard);
			for (int round = 0; round < O.MaxRounds; round++)
			{
				if (Hard.Count > 0 && O.Levels.Count > 0) SearchRound();
				var add = Confirm();
				Log($"round {round}: pool {Pool.Count}, hard {Hard.Count}, " + string.Join(" ", Levels.Values.Select(l => $"{l.Name} {(l.Feasible ? l.Actions.ToString() : "-")}"))
					+ $", {add.Count} days to add, {Flows} flows");
				if (add.Count == 0 || !BudgetLeft) break;
				foreach (int d in add) Hard.Add(d);
			}
			bool any = false;
			foreach (var name in new[] { "H" })
			{
				if (!O.Levels.Contains(name) || !Levels.TryGetValue(name, out var lev) || !lev.Feasible) continue;
				var use = lev.Schedule.GroupBy(i => i).OrderByDescending(gr => gr.Count()).Select(gr => gr.Key).ToList();
				var b = Pool[use[0]];
				foreach (int ci in use.Skip(1))
				{
					var c = Pool[ci];
					var p = Minimal(c, b, Enumerable.Range(0, lev.Schedule.Length).Where(t => lev.Schedule[t] == ci).ToList(), "polish" + name);
					if (p != c) { p.Polished = true; p.Keep = true; any = true; }
				}
			}
			if (any) Confirm();
		}
	}
}
