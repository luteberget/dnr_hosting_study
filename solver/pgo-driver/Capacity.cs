using System;
using System.Collections.Generic;
using System.Linq;

namespace PgoDriver
{
	/// <summary>
	/// Capacity of the customer per configuration and hour. The capacity R(c, t) is the largest nameplate x (MW) such that
	/// configuration c meets every limit of the region in hour t with the customer at x times its profile s(t). It is
	/// kept as a lower and an upper bound per hour and refined by bisection only where needed:
	/// <list type="bullet">
	/// <item>The upper bound comes from one flow without the customer. For a load, on every rated line of the customer's
	/// path, adding dP at the customer raises the sending end flow by at least dP, so dP is at most
	/// sqrt((1.0001 IMax)^2 v - Q^2) - P, and the provider likewise. With rooftop solar on the case, the bound is
	/// widened (3 % and 0.02 MW), since added load can lower the losses under reverse flow. For an injecting customer the
	/// bound is <see cref="RMax"/> where the hour meets its limits without the customer, and 0 otherwise.</item>
	/// <item>A flow with the customer at a trial size raises the lower bound (fits) or lowers the upper bound.</item>
	/// </list>
	/// Minima over groups of hours are found exactly (to the tolerance) by bisecting only the hours that can be lower
	/// than the best one found.
	/// </summary>
	public class Capacity
	{
		/// <summary>Capacities above this (MW) are not resolved</summary>
		public const double RMax = 15.0;
		/// <summary>Default tolerance (MW)</summary>
		public const double Tol = 0.002;

		readonly Grid _g;
		readonly Loads _loads;
		readonly BatchFlow _flow;
		readonly Region _region;
		readonly bool _hasPv;
		readonly int _sign;
		/// <summary>Hours of the year that are evaluated (positions 0..H-1)</summary>
		public readonly int[] Hours;
		/// <summary>Number of evaluated hours</summary>
		public int H => Hours.Length;
		/// <summary>Customer profile magnitude per evaluated hour</summary>
		readonly double[] _s;
		readonly Dictionary<string, (Tree tree, double[] lb, double[] ub)> _cfg = new Dictionary<string, (Tree, double[], double[])>();

		/// <summary>Constructor. The customer's sign is that of its profile (negative for a generator).</summary>
		public Capacity(Grid g, Loads loads, Region region, int[] hours, bool hasPv)
		{
			_g = g; _loads = loads; _region = region; Hours = hours; _hasPv = hasPv;
			_flow = new BatchFlow(g, loads);
			_s = hours.Select(t => Math.Abs(loads.Profile[t])).ToArray();
			_sign = loads.Profile.Any(x => x < 0) ? -1 : 1;
		}

		/// <summary>Number of period flows computed</summary>
		public long Flows => _flow.Flows;

		static string Key(bool[] open) => string.Join(",", Enumerable.Range(0, open.Length).Where(e => open[e]));

		/// <summary>Lower and upper bounds of a configuration, computing the upper bounds first. Null if not radial.</summary>
		public (double[] lb, double[] ub)? Bounds(bool[] open)
		{
			string k = Key(open);
			if (_cfg.TryGetValue(k, out var c))
				return c.tree == null ? null : (c.lb, c.ub);
			var tree = Tree.Build(_g, open);
			if (tree == null)
			{
				_cfg[k] = (null, null, null);
				return null;
			}
			var g = _g;
			int node = _loads.CustomerBus;
			var path = new List<int>();
			for (int n = node; tree.PLine[n] >= 0; n = tree.Parent[n])
				if (!double.IsInfinity(g.IMax[tree.PLine[n]])) path.Add(tree.PLine[n]);
			int root = tree.Root[node], rootPos = Array.IndexOf(g.Providers, root);
			var res = new PeriodMeasure[H];
			var rec = new FlowRecord(g, path.ToArray(), H);
			_flow.Evaluate(tree, Hours, 0.0, res, rec, _region);
			var ub = new double[H];
			for (int i = 0; i < H; i++)
			{
				double u = RMax;
				if (_sign > 0)
				{
					for (int a = 0; a < path.Count; a++)
					{
						int e = path[a];
						double v = rec.SeriesV2[a][i], Pf = rec.SeriesP[a][i], I = rec.Series[a][i] / 1000.0;
						double q2 = Math.Max(I * I * v - Pf * Pf, 0.0);
						double cap2 = Math.Pow(g.IMax[e] * 1.0001 / 1000.0, 2) * v;
						u = Math.Min(u, Math.Sqrt(Math.Max(cap2 - q2, 0.0)) - Pf);
					}
					if (!double.IsInfinity(g.ProvCap[rootPos]))
						u = Math.Min(u, g.ProvCap[rootPos] * 1.0001 - rec.ProviderP[rootPos][i]);
					u = res[i].Fits ? Math.Max(u, 0.0) : 0.0;
				}
				else
					u = res[i].Fits ? RMax : 0.0;
				ub[i] = u / _s[i] + 1e-9;
				if (_sign > 0 && _hasPv) ub[i] = ub[i] * 1.03 + 0.02 / _s[i];
			}
			_cfg[k] = (tree, new double[H], ub);
			return (_cfg[k].Item2, ub);
		}

		/// <summary>Whether the customer fits at theta (per position) in the hours at the given positions. Updates the bounds.</summary>
		public bool[] Test(bool[] open, int[] idx, double[] theta)
		{
			var c = _cfg[Key(open)];
			var res = new PeriodMeasure[idx.Length];
			_flow.Evaluate(c.tree, idx.Select(i => Hours[i]).ToArray(), theta, res, null, _region);   // the profile carries the sign
			var ok = new bool[idx.Length];
			for (int i = 0; i < idx.Length; i++)
			{
				ok[i] = res[i].Fits;
				int h = idx[i];
				if (ok[i]) c.lb[h] = Math.Max(c.lb[h], theta[i]);
				else c.ub[h] = Math.Min(c.ub[h], theta[i]);
			}
			return ok;
		}

		/// <summary>Bisection until upper and lower bound are within tol at the given positions</summary>
		public void Bisect(bool[] open, IEnumerable<int> idx, double tol = Tol)
		{
			var (lb, ub) = Bounds(open).Value;
			var w = idx.ToArray();
			while (true)
			{
				w = w.Where(i => ub[i] - lb[i] > tol).ToArray();
				if (w.Length == 0) return;
				Test(open, w, w.Select(i => 0.5 * (lb[i] + ub[i])).ToArray());
			}
		}

		/// <summary>Exact (to tol) minimum of the capacity over each group of positions, the achievable lower end. -1 for
		/// every group if the configuration is not radial.</summary>
		public double[] GroupMin(bool[] open, IList<int[]> groups, int K = 2, double tol = Tol)
		{
			var b = Bounds(open);
			if (b == null) return groups.Select(_ => -1.0).ToArray();
			var (lb, ub) = b.Value;
			var first = groups.Where(gr => gr.Length > 0).SelectMany(gr => gr.OrderBy(i => ub[i]).Take(K)).ToArray();
			Bisect(open, first.Where(i => lb[i] < ub[i] - tol), tol);
			var idx = new List<int>(); var th = new List<double>();
			foreach (var gr in groups)
			{
				double v = gr.Min(i => ub[i]);
				foreach (int i in gr) if (lb[i] < v - tol) { idx.Add(i); th.Add(v - tol); }
			}
			if (idx.Count > 0) Test(open, idx.ToArray(), th.ToArray());
			var rest = groups.SelectMany(gr => { double v = gr.Min(i => ub[i]); return gr.Where(i => lb[i] < v - tol); }).ToArray();
			Bisect(open, rest, tol);
			return groups.Select(gr => gr.Min(i => lb[i])).ToArray();
		}
	}
}
