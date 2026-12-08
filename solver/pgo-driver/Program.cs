// pgo-driver: the power flow of a radial configuration over many hours, on a case folder.
//
// A case folder holds network.json and start.json (PGO's format), year.json and year.bin (the loads of every
// consumer per hour, and optionally the new customer's node and profile), and optionally case.json, whose
// region_nodes and region_providers restrict the limits that are checked, and has_pv says whether the case has
// rooftop solar.
//
//   pgo-driver flow CASE --out FILE [--open FILE] [--hours FILE] [--factors FILE] [--lines FILE] [--size MW]
//       Iterated DistFlow (BatchFlow.cs) of one configuration over the hours. --open is a JSON list of the open
//       switches (default start.json), --hours a JSON list of hours (default all), --factors a JSON list with a
//       factor per consumer column of year.bin, --lines a JSON list of lines whose current is written per hour,
//       --size the customer's size in MW. Writes the peak current of every line, the current of the listed lines
//       per hour, the active power out of every provider per hour, and the limit measures per hour.
//   pgo-driver check CASE
//       Exact checks served on stdin and stdout, one JSON request per line,
//       {"configs": [[open switches], ...], "size": MW, "hours": [...], "per_hour": false}. Answers per configuration
//       whether it meets every limit of the region in every hour, its largest violation and the hour of it, and with
//       per_hour the fit and the violation of every hour. A configuration that is not radial or leaves a bus
//       unsupplied fails with violation 1e300 and hour -1.
//   pgo-driver search CASE --out FILE [--budget FLOWS]
//       The largest size of the new customer that a schedule of each level can host, found by search (Levels.cs,
//       Search.cs, Capacity.cs). F is one configuration all year, S2 two configurations on two blocks of days, and H
//       one configuration per hour. Writes per level the size, the smallest size at which the search failed, the
//       switch actions, the losses, the schedule (as runs of configurations) and the hours it violates on a fresh
//       evaluation, and the configurations of all schedules. --budget caps the flows of one search (default 2e6).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace PgoDriver
{
	static class Program
	{
		static int Main(string[] args)
		{
			if (args.Length < 2)
			{
				Console.Error.WriteLine("usage: pgo-driver flow|check|search CASE [--option value ...]");
				return 2;
			}
			var o = new Dictionary<string, string>();
			for (int i = 2; i + 1 < args.Length; i += 2) o[args[i].TrimStart('-')] = args[i + 1];
			var watch = Stopwatch.StartNew();
			string dir = args[1];
			var net = Grid.ReadNetwork(dir);
			var g = new Grid(net);
			var start = Grid.ReadStart(net, dir);
			var loads = Loads.Read(g, dir);
			switch (args[0])
			{
				case "flow":
					double size = o.TryGetValue("size", out var sz) ? double.Parse(sz, System.Globalization.CultureInfo.InvariantCulture) : 0.0;
					var hours = o.TryGetValue("hours", out var hf) ? Json<List<int>>(hf) : Enumerable.Range(0, loads.T).ToList();
					if (o.TryGetValue("factors", out var ff)) loads = loads.Scaled(Json<double[]>(ff));
					var open = o.TryGetValue("open", out var of) ? g.OpenOf(Json<List<string>>(of)) : g.OpenOf(start);
					var lines = o.TryGetValue("lines", out var lf) ? Json<List<string>>(lf).Select(n => g.LineIdx[n]).ToArray() : new int[0];
					File.WriteAllText(o["out"], Flow(g, loads, open, hours, size, lines).ToString(Formatting.None));
					break;
				case "check":
					Check(g, loads, ReadRegion(g, dir));
					return 0;
				case "search":
					File.WriteAllText(o["out"], Search(g, loads, ReadRegion(g, dir), HasPv(dir), g.OpenOf(start), o).ToString(Formatting.None));
					break;
				default:
					Console.Error.WriteLine($"unknown command {args[0]}");
					return 2;
			}
			Console.Error.WriteLine($"{args[0]}: {watch.Elapsed.TotalSeconds:F1} s");
			return 0;
		}

		static T Json<T>(string file) => JsonConvert.DeserializeObject<T>(File.ReadAllText(file));

		static JArray Arr(IEnumerable<double> x) => new JArray(x.Select(v => (object)v));

		/// <summary>The region of case.json (region_nodes, region_providers), or null (every limit) without it</summary>
		static Region ReadRegion(Grid g, string dir)
		{
			var f = Path.Combine(dir, "case.json");
			if (!File.Exists(f)) return null;
			var h = JObject.Parse(File.ReadAllText(f));
			var nodes = new HashSet<string>(h["region_nodes"].Select(x => x.Value<string>()));
			var provs = new HashSet<string>(h["region_providers"].Select(x => x.Value<string>()));
			var bus = g.BusNames.Select(nodes.Contains).ToArray();
			return new Region
			{
				Bus = bus,
				Line = Enumerable.Range(0, g.E).Select(e => bus[g.Fr[e]] && bus[g.To[e]]).ToArray(),
				Provider = g.Providers.Select(p => provs.Contains(g.BusNames[p])).ToArray(),
			};
		}

		/// <summary>Whether case.json says the case has rooftop solar</summary>
		static bool HasPv(string dir) => JObject.Parse(File.ReadAllText(Path.Combine(dir, "case.json")))["has_pv"].Value<bool>();

		/// <summary>The flow command</summary>
		static JObject Flow(Grid g, Loads loads, bool[] open, List<int> hours, double size, int[] seriesLines)
		{
			var tree = Tree.Build(g, open) ?? throw new ArgumentException("the configuration is not radial");
			var res = new PeriodMeasure[hours.Count];
			var rec = new FlowRecord(g, seriesLines, hours.Count);
			new BatchFlow(g, loads).Evaluate(tree, hours, size, res, rec);
			return new JObject
			{
				["line_names"] = new JArray(g.LineNames),
				["line_peak"] = Arr(rec.LinePeak),
				["series"] = new JObject(seriesLines.Select((e, i) => new JProperty(g.LineNames[e], Arr(rec.Series[i])))),
				["provider_p"] = new JObject(g.Providers.Select((b, i) => new JProperty(g.BusNames[b], Arr(rec.ProviderP[i])))),
				["irel"] = Arr(res.Select(m => m.IRel)),
				["vhi"] = Arr(res.Select(m => m.VHi)),
				["vlo"] = Arr(res.Select(m => m.VLo)),
				["prov"] = Arr(res.Select(m => m.Prov)),
				["loss"] = Arr(res.Select(m => m.Loss)),
				["ok"] = new JArray(res.Select(m => m.Ok)),
			};
		}

		/// <summary>The check command</summary>
		static void Check(Grid g, Loads loads, Region region)
		{
			var flow = new BatchFlow(g, loads);
			string line;
			while ((line = Console.In.ReadLine()) != null)
			{
				if (line.Trim().Length == 0) continue;
				var q = JObject.Parse(line);
				double size = q["size"].Value<double>();
				var hours = q["hours"].Select(x => x.Value<int>()).ToList();
				bool perHour = q["per_hour"]?.Value<bool>() ?? false;
				var fits = new JArray(); var viol = new JArray(); var worst = new JArray(); var hourFits = new JArray(); var hourViol = new JArray();
				foreach (var c in q["configs"])
				{
					var tree = Tree.Build(g, g.OpenOf(c.Select(x => x.Value<string>())));
					if (tree == null || tree.ReachedCount < g.N)
					{
						fits.Add(false); viol.Add(1e300); worst.Add(-1);
						if (perHour) { hourFits.Add(new JArray(hours.Select(_ => false))); hourViol.Add(new JArray(hours.Select(_ => 1e300))); }
						continue;
					}
					var res = new PeriodMeasure[hours.Count];
					flow.Evaluate(tree, hours, size, res, null, region);
					int w = 0;
					for (int i = 1; i < hours.Count; i++) if (res[i].Viol > res[w].Viol) w = i;
					fits.Add(res.All(m => m.Fits)); viol.Add(res[w].Viol); worst.Add(hours[w]);
					if (perHour) { hourFits.Add(new JArray(res.Select(m => m.Fits))); hourViol.Add(new JArray(res.Select(m => m.Viol))); }
				}
				var answer = new JObject { ["fits"] = fits, ["viol"] = viol, ["worst"] = worst };
				if (perHour) { answer["hour_fits"] = hourFits; answer["hour_viol"] = hourViol; }
				Console.Out.WriteLine(answer.ToString(Formatting.None));
				Console.Out.Flush();
			}
		}

		/// <summary>The search command</summary>
		static JObject Search(Grid g, Loads loads, Region region, bool hasPv, bool[] start, Dictionary<string, string> o)
		{
			var opt = new SearchOptions();
			if (o.TryGetValue("budget", out var b)) opt.Budget = long.Parse(b);
			var lv = new Levels(g, loads, region, start, opt) { Log = m => Console.Error.WriteLine(m) };
			lv.Run(hasPv);
			// the configurations of all schedules, numbered in order of first use
			var cfgs = new List<bool[]>(); var keys = new Dictionary<string, int>();
			int Id(bool[] open) { var k = g.Key(open); if (!keys.TryGetValue(k, out int i)) { keys[k] = i = cfgs.Count; cfgs.Add(open); } return i; }
			Id(start);
			var levels = new JObject();
			foreach (var r in lv.Result.Values)
			{
				var sch = r.Schedule;
				var ids = sch.Schedule.Select(i => Id(r.Configs[i])).ToArray();
				// runs of the schedule: [first hour, configuration] at every change
				var runs = new JArray();
				for (int t = 0; t < ids.Length; t++) if (t == 0 || ids[t] != ids[t - 1]) runs.Add(new JArray(t, ids[t]));
				levels[r.Name] = new JObject
				{
					["size"] = r.Size, ["upper"] = double.IsInfinity(r.Upper) ? null : (JToken)r.Upper,
					["actions"] = sch.Actions, ["changes"] = sch.Changes, ["loss_mwh"] = double.IsNaN(sch.LossMwh) ? null : (JToken)sch.LossMwh,
					["days_switching_within"] = Enumerable.Range(0, ids.Length / 24).Count(d => Enumerable.Range(1, 23).Any(h => ids[d * 24 + h] != ids[d * 24])),
					["violated_hours"] = lv.Violated(r.Name),
					["runs"] = runs,
				};
			}
			return new JObject
			{
				["normal_capacity"] = lv.NormalCapacity,
				["levels"] = levels,
				["configs"] = new JArray(cfgs.Select(c => new JArray(g.OpenNames(c)))),
				["calls"] = new JArray(lv.Calls.Select(c => new JObject { ["level"] = c.level, ["size"] = c.size, ["found"] = new JArray(c.found), ["flows"] = c.flows })),
				["flows"] = lv.Flows,
				["options"] = JObject.FromObject(new { opt.Budget, Levels.RelTol }),
			};
		}
	}
}
