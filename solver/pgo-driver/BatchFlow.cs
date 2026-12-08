using System;
using System.Collections.Generic;
using System.Linq;

namespace PgoDriver
{
	/// <summary>Limit measures of one period</summary>
	public struct PeriodMeasure
	{
		/// <summary>Largest relative current excess (I / IMax - 1), largest relative voltage excess above VMax and below VMin
		/// at consumers, largest relative provider overload</summary>
		public double IRel, VHi, VLo, Prov;
		/// <summary>Violation, the sum of the relative excesses over the limits of the region (voltage weighted by
		/// <see cref="BatchFlow.VoltageWeight"/>), 0 where it fits. The search minimizes it.</summary>
		public double Viol;
		/// <summary>Soft penalty, the sum of the loadings above 90 % of the current and provider limits and voltages within
		/// 0.5 % of their limits. It breaks ties in the search toward configurations with room.</summary>
		public double Soft;
		/// <summary>Losses (MW)</summary>
		public double Loss;
		/// <summary>The flow converged</summary>
		public bool Ok;
		/// <summary>The flow converged and every line, bus and provider of the region is within its limit (currents and
		/// provider output up to 1.0001 times the limit, voltages within 0.001 % of their limits)</summary>
		public bool Fits;
	}

	/// <summary>The lines, buses and providers whose limits are checked (all if null)</summary>
	public class Region
	{
		/// <summary>Masks by line and bus index, and by provider position in <see cref="Grid.Providers"/></summary>
		public bool[] Line, Bus, Provider;
	}

	/// <summary>Flow quantities recorded over the evaluated periods, in the order of the periods</summary>
	public class FlowRecord
	{
		/// <summary>Peak current (A) of each line over the periods, 0 on open lines</summary>
		public double[] LinePeak;
		/// <summary>Lines whose current is recorded per period</summary>
		public int[] SeriesLines;
		/// <summary>Current (A), sending end active power (MW) and squared voltage at the sending bus (kV^2) of each series
		/// line per period</summary>
		public double[][] Series, SeriesP, SeriesV2;
		/// <summary>Active power (MW) out of each provider per period</summary>
		public double[][] ProviderP;
		/// <summary>If set, voltage (kV) of every bus and current (A) of every line per period</summary>
		public double[][] V, I;

		/// <summary>An empty record for a grid, the given series lines and a number of periods</summary>
		public FlowRecord(Grid g, int[] seriesLines, int periods)
		{
			LinePeak = new double[g.E];
			SeriesLines = seriesLines;
			Series = new double[seriesLines.Length][]; SeriesP = new double[seriesLines.Length][]; SeriesV2 = new double[seriesLines.Length][];
			for (int i = 0; i < seriesLines.Length; i++) { Series[i] = new double[periods]; SeriesP[i] = new double[periods]; SeriesV2[i] = new double[periods]; }
			ProviderP = new double[g.Providers.Length][];
			for (int i = 0; i < g.Providers.Length; i++) ProviderP[i] = new double[periods];
		}
	}

	/// <summary>
	/// Iterated DistFlow for one radial configuration on many periods at once. The same fixed point as PGO's
	/// <c>IteratedDistFlowProvider</c> (branch flow form with squared voltage and current magnitudes), computed with plain
	/// arrays over a chunk of periods instead of one flow object per period. The <c>flow-check</c> command compares the
	/// two.
	/// </summary>
	public class BatchFlow
	{
		const int Chunk = 128;
		/// <summary>Weight of a relative voltage excess against a relative current excess in <see cref="PeriodMeasure.Viol"/></summary>
		public const double VoltageWeight = 10.0;
		readonly Grid _g;
		readonly Loads _loads;
		readonly double[] _p, _q, _v, _l, _sp, _sq;

		/// <summary>Number of period flows computed</summary>
		public long Flows { get; private set; }

		/// <summary>Constructor</summary>
		public BatchFlow(Grid g, Loads loads)
		{
			_g = g; _loads = loads;
			int n = g.N * Chunk;
			_p = new double[n]; _q = new double[n]; _v = new double[n]; _l = new double[n]; _sp = new double[n]; _sq = new double[n];
		}

		/// <summary>Measures of the configuration (tree) in the given periods with the customer at <paramref name="size"/> MW.
		/// If <paramref name="record"/> is given, its quantities are filled in for the periods.</summary>
		public void Evaluate(Tree t, IList<int> periods, double size, PeriodMeasure[] result, FlowRecord record = null, Region region = null)
			=> Evaluate(t, periods, Enumerable.Repeat(size, periods.Count).ToArray(), result, record, region);

		/// <summary>As above with the customer's size per period</summary>
		public void Evaluate(Tree t, IList<int> periods, double[] sizes, PeriodMeasure[] result, FlowRecord record = null, Region region = null)
		{
			for (int s0 = 0; s0 < periods.Count; s0 += Chunk)
				Run(t, periods, s0, Math.Min(Chunk, periods.Count - s0), sizes, result, record, region);
		}

		void Run(Tree t, IList<int> periods, int s0, int K, double[] sizes, PeriodMeasure[] res, FlowRecord rec, Region reg)
		{
			var g = _g; var L = _loads;
			int N = g.N;
			double[] p = _p, q = _q, v = _v, l = _l, sp = _sp, sq = _sq;
			// node loads, node major [n * K + j]
			Array.Clear(p, 0, N * K); Array.Clear(q, 0, N * K);
			int C = L.C;
			for (int j = 0; j < K; j++)
			{
				int tt = periods[s0 + j];
				int b0 = tt * C;
				for (int c = 0; c < C; c++)
				{
					int n = L.ConsBus[c];
					p[n * K + j] += L.P[b0 + c];
					q[n * K + j] += L.Q[b0 + c];
				}
				if (L.CustomerBus >= 0 && sizes[s0 + j] != 0)
					p[L.CustomerBus * K + j] += sizes[s0 + j] * L.Profile[tt];
			}
			var order = t.Order;
			// initial values: voltage of the root, no current
			var rootV2 = new Dictionary<int, double>();
			for (int pi = 0; pi < g.Providers.Length; pi++)
			{
				int pr = g.Providers[pi];
				rootV2[pr] = g.ProvV2[pi];
				for (int j = 0; j < K; j++) v[pr * K + j] = g.ProvV2[pi];
			}
			foreach (int n in order)
			{
				double v0 = rootV2[t.Root[n]];
				for (int j = 0; j < K; j++) { v[n * K + j] = v0; l[n * K + j] = 0; }
			}
			bool ok = true;
			int it;
			for (it = 0; it < 80; it++)
			{
				// backward sweep: sending end power of each bus's upstream line
				foreach (int pr in g.Providers)
					for (int j = 0; j < K; j++) { sp[pr * K + j] = p[pr * K + j]; sq[pr * K + j] = q[pr * K + j]; }
				foreach (int n in order)
				{
					int b = n * K;
					for (int j = 0; j < K; j++) { sp[b + j] = p[b + j]; sq[b + j] = q[b + j]; }
				}
				for (int i = order.Length - 1; i >= 0; i--)
				{
					int c = order[i], u = t.Parent[c], e = t.PLine[c];
					double r = g.R[e], x = g.X[e];
					int bc = c * K, bu = u * K;
					for (int j = 0; j < K; j++)
					{
						double P = sp[bc + j] + r * l[bc + j];
						double Q = sq[bc + j] + x * l[bc + j];
						sp[bc + j] = P; sq[bc + j] = Q;
						sp[bu + j] += P; sq[bu + j] += Q;
					}
				}
				// forward sweep: currents from the parent's voltage, then the child's voltage
				double diff = 0;
				for (int i = 0; i < order.Length; i++)
				{
					int c = order[i], u = t.Parent[c], e = t.PLine[c];
					double r = g.R[e], x = g.X[e], z2 = r * r + x * x;
					int bc = c * K, bu = u * K;
					for (int j = 0; j < K; j++)
					{
						double P = sp[bc + j], Q = sq[bc + j], vu = v[bu + j];
						double ln = (P * P + Q * Q) / vu;
						double vn = vu - 2 * (r * P + x * Q) + z2 * ln;
						double d1 = Math.Abs(ln - l[bc + j]), d2 = Math.Abs(vn - v[bc + j]);
						if (d1 > diff) diff = d1;
						if (d2 > diff) diff = d2;
						l[bc + j] = ln; v[bc + j] = vn;
					}
				}
				if (double.IsNaN(diff) || double.IsInfinity(diff)) { ok = false; break; }
				if (it > 0 && diff < 1e-9) break;
			}
			if (it >= 80) ok = false;
			Flows += K;
			for (int j = 0; j < K; j++)
				res[s0 + j] = new PeriodMeasure { Ok = ok, Fits = ok, IRel = ok ? -1 : 1e6, VHi = -1, VLo = -1, Prov = -1, Viol = ok ? 0 : 1e6, Soft = ok ? 0 : 1e6 };
			if (!ok)
				return;
			foreach (int c in order)
			{
				int e = t.PLine[c], bc = c * K;
				double r = g.R[e], im = g.IMax[e];
				bool lineIn = reg == null || reg.Line[e], busIn = reg == null || reg.Bus[c];
				for (int j = 0; j < K; j++)
				{
					double I = Math.Sqrt(Math.Max(l[bc + j], 0)) * 1000.0;
					res[s0 + j].Loss += r * l[bc + j];
					if (!double.IsInfinity(im))
					{
						double rel = I / im;
						res[s0 + j].IRel = Math.Max(res[s0 + j].IRel, rel - 1);
						if (!lineIn) continue;
						if (rel > 1.0001) { res[s0 + j].Fits = false; res[s0 + j].Viol += rel - 1; }
						if (rel > 0.9) res[s0 + j].Soft += rel - 0.9;
					}
				}
				if (rec != null)
					for (int j = 0; j < K; j++)
					{
						double I = Math.Sqrt(Math.Max(l[bc + j], 0)) * 1000.0;
						if (I > rec.LinePeak[e]) rec.LinePeak[e] = I;
					}
				double vmax = g.VMax[c], vmin = g.VMin[c];
				for (int j = 0; j < K; j++)
				{
					double V = Math.Sqrt(Math.Max(v[bc + j], 0));
					if (g.IsConsumer[c])
					{
						res[s0 + j].VHi = Math.Max(res[s0 + j].VHi, V / vmax - 1);
						res[s0 + j].VLo = Math.Max(res[s0 + j].VLo, vmin > 0 ? 1 - V / vmin : -1);
					}
					if (!busIn) continue;
					double hi = V / vmax - 1, lo = vmin > 0 ? 1 - V / vmin : -1;
					if (hi > 1e-5 || lo > 1e-5) { res[s0 + j].Fits = false; res[s0 + j].Viol += VoltageWeight * Math.Max(hi, lo); }
					if (hi > -0.005) res[s0 + j].Soft += VoltageWeight * (hi + 0.005);
					if (lo > -0.005) res[s0 + j].Soft += VoltageWeight * (lo + 0.005);
				}
			}
			for (int pi = 0; pi < g.Providers.Length; pi++)
			{
				int bp = g.Providers[pi] * K;
				double cap = g.ProvCap[pi];
				bool provIn = reg == null || reg.Provider[pi];
				for (int j = 0; j < K; j++)
				{
					if (!double.IsInfinity(cap))
					{
						double rel = Math.Abs(sp[bp + j]) / cap;
						res[s0 + j].Prov = Math.Max(res[s0 + j].Prov, rel - 1);
						if (provIn && rel > 1.0001) { res[s0 + j].Fits = false; res[s0 + j].Viol += rel - 1; }
						if (provIn && rel > 0.9) res[s0 + j].Soft += rel - 0.9;
					}
					if (rec != null) rec.ProviderP[pi][s0 + j] = sp[bp + j];
				}
			}
			if (rec != null && rec.V != null)
			{
				for (int j = 0; j < K; j++)
				{
					var vj = rec.V[s0 + j] = new double[N];
					var ij = rec.I[s0 + j] = new double[g.E];
					for (int n = 0; n < N; n++) vj[n] = Math.Sqrt(Math.Max(v[n * K + j], 0));
					foreach (int c in order) ij[t.PLine[c]] = Math.Sqrt(Math.Max(l[c * K + j], 0)) * 1000.0;
				}
			}
			if (rec != null)
			{
				for (int i = 0; i < rec.SeriesLines.Length; i++)
				{
					int e = rec.SeriesLines[i];
					int c = t.PLine[g.Fr[e]] == e ? g.Fr[e] : t.PLine[g.To[e]] == e ? g.To[e] : -1;
					for (int j = 0; j < K; j++)
					{
						rec.Series[i][s0 + j] = c < 0 ? 0 : Math.Sqrt(Math.Max(l[c * K + j], 0)) * 1000.0;
						rec.SeriesP[i][s0 + j] = c < 0 ? 0 : sp[c * K + j];
						rec.SeriesV2[i][s0 + j] = c < 0 ? 0 : v[t.Parent[c] * K + j];
					}
				}
			}
		}
	}
}
