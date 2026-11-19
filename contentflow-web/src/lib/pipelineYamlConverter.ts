import { Node, Edge, MarkerType } from "reactflow";
import yaml from "js-yaml";
import type { ExecutorWithUI } from "./executorUiMapper";
import { pipeline } from "stream";

/** A target of a conditional edge: the executor id and, optionally, its routing condition. */
export interface ConditionalEdgeTarget {
  target: string;
  condition?: string;
}

/**
 * How a source routes items over its conditional connections:
 * "first" = first match (YAML `conditional`), "all" = every match (YAML `conditional_parallel`).
 */
export type EdgeRoutingMode = "first" | "all";

/** Condition data carried by a canvas edge (`edge.data`). */
export interface EdgeConditionData {
  condition?: string;
  isDefault?: boolean;
  routingMode?: EdgeRoutingMode;
}

export interface EdgeConditionUpdate {
  condition?: string;
  isDefault?: boolean;
  routingMode: EdgeRoutingMode;
  /** Make the connection an ordinary one again (its condition, default flag and mode are dropped). */
  removeFromRouting?: boolean;
}

/** YAML condition value that marks the default route of a conditional edge. */
export const DEFAULT_ROUTE_CONDITION = "default";

const EDGE_LABEL_MAX_LENGTH = 32;
const PLAIN_EDGE_STYLE = { stroke: "hsl(var(--secondary))", strokeWidth: 2 };
const CONDITIONAL_EDGE_STYLE = { stroke: "hsl(var(--primary))", strokeWidth: 2, strokeDasharray: "6 4" };

export interface PipelineYamlFormat {
  pipeline: {
    name?: string;
    description?: string;
    executors: Array<{
      id: string;
      name: string;
      type: string;
      position: { x: number; y: number };
      description?: string;
      settings?: Record<string, any>;
    }>;
    edges: Array<{
      from: string | string[];
      to: string | Array<string | ConditionalEdgeTarget>;
      type?: "sequential" | "parallel" | "join" | "conditional" | "conditional_parallel";
      wait_strategy?: "all" | "any";
      description?: string;
    }>;
    execution_sequence?: string[];
  };
}

type YamlEdge = PipelineYamlFormat["pipeline"]["edges"][number];

const isTargetObject = (value: unknown): value is ConditionalEdgeTarget =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** True when the edge carries a condition or is the default route. */
export function hasEdgeCondition(edge: Edge): boolean {
  const data = edge.data as EdgeConditionData | undefined;
  return !!data?.isDefault || !!data?.condition?.trim();
}

/**
 * True when the edge belongs to the conditional routing of its source: it has a condition, is the default
 * route, or carries the routing mode (an unconditional target of a conditional edge). The other connections
 * of the same source are ordinary edges, written as sequential, parallel or join edges.
 */
export function isInConditionalRouting(edge: Edge): boolean {
  const mode = (edge.data as EdgeConditionData | undefined)?.routingMode;
  return hasEdgeCondition(edge) || mode === "first" || mode === "all";
}

/** The connections of `source` that take part in its conditional routing. */
export function getConditionalRoutingEdges(edges: Edge[], source: string): Edge[] {
  return edges.filter((edge) => edge.source === source && isInConditionalRouting(edge));
}

function buildEdgeLabel(data: EdgeConditionData): string {
  const text = data.isDefault ? DEFAULT_ROUTE_CONDITION : (data.condition ?? "").replace(/\s+/g, " ").trim();
  return text.length > EDGE_LABEL_MAX_LENGTH ? `${text.slice(0, EDGE_LABEL_MAX_LENGTH - 1).trimEnd()}…` : text;
}

/**
 * Return the edge carrying the given condition data and the presentation that matches it:
 * a dashed line and a label (the condition, or `default`) when it has a condition,
 * the plain connection style otherwise. Empty data makes the edge an ordinary connection (no condition,
 * default flag or routing mode). Data with only a routing mode keeps the edge in its source's conditional
 * routing as an unconditional target.
 */
export function setEdgeConditionData(edge: Edge, data: EdgeConditionData): Edge {
  const clean: EdgeConditionData = {};
  const condition = data.isDefault ? undefined : data.condition?.trim() || undefined;
  if (condition) clean.condition = condition;
  if (data.isDefault) clean.isDefault = true;
  if (data.routingMode) clean.routingMode = data.routingMode;

  const nextData: Record<string, unknown> = { ...(edge.data ?? {}) };
  delete nextData.condition;
  delete nextData.isDefault;
  delete nextData.routingMode;
  Object.assign(nextData, clean);

  // Drop the previous label and data; they are rebuilt from the condition below
  const {
    label, labelStyle, labelShowBg, labelBgStyle, labelBgPadding, labelBgBorderRadius, ariaLabel, data: previousData,
    ...rest
  } = edge;
  const base: Edge = Object.keys(nextData).length > 0 ? { ...rest, data: nextData } : rest;

  if (!hasEdgeCondition({ ...base, data: clean } as Edge)) {
    return { ...base, animated: true, style: { ...PLAIN_EDGE_STYLE } };
  }

  return {
    ...base,
    animated: false,
    style: { ...CONDITIONAL_EDGE_STYLE },
    label: buildEdgeLabel(clean),
    labelStyle: {
      fontSize: 11,
      fontWeight: 600,
      fontStyle: clean.isDefault ? "italic" : "normal",
      fill: "hsl(var(--foreground))",
    },
    labelShowBg: true,
    labelBgStyle: { fill: "hsl(var(--card))", stroke: "hsl(var(--primary))", strokeWidth: 1 },
    labelBgPadding: [6, 3],
    labelBgBorderRadius: 4,
    ariaLabel: `Condition: ${clean.isDefault ? DEFAULT_ROUTE_CONDITION : clean.condition}`,
  };
}

/**
 * Apply an edit of the condition dialog: set the condition or default flag of one connection and the
 * routing mode of the conditional routing of its source. Saving makes the connection part of that routing
 * (the other, untouched connections of the source stay ordinary). `removeFromRouting` makes it ordinary
 * again. When no connection of the routing keeps a condition or default, all of them go back to ordinary
 * connections.
 */
export function applyEdgeCondition(edges: Edge[], edgeId: string, update: EdgeConditionUpdate): Edge[] {
  const edited = edges.find((edge) => edge.id === edgeId);
  if (!edited) return edges;
  const remove = !!update.removeFromRouting;

  const fieldsOf = (edge: Edge): EdgeConditionData => {
    const data = edge.data as EdgeConditionData | undefined;
    if (edge.id !== edgeId) return { condition: data?.condition, isDefault: data?.isDefault };
    return remove ? {} : { condition: update.condition, isDefault: update.isDefault };
  };

  const routing = edges.filter(
    (edge) => edge.source === edited.source && (edge.id === edgeId ? !remove : isInConditionalRouting(edge))
  );
  const routingIds = new Set(routing.map((edge) => edge.id));
  const routingIsConditional = routing.some((edge) => hasEdgeCondition({ ...edge, data: fieldsOf(edge) } as Edge));

  return edges.map((edge) => {
    if (edge.source !== edited.source) return edge;

    // Nothing conditional is left: every connection that took part goes back to an ordinary one
    if (!routingIsConditional) {
      return edge.id === edgeId || isInConditionalRouting(edge) ? setEdgeConditionData(edge, {}) : edge;
    }
    if (edge.id === edgeId) {
      return setEdgeConditionData(edge, remove ? {} : { ...fieldsOf(edge), routingMode: update.routingMode });
    }
    if (remove || !routingIds.has(edge.id)) return edge;
    return setEdgeConditionData(edge, { ...fieldsOf(edge), routingMode: update.routingMode });
  });
}

/** Routing mode of a conditional routing, from its connections ("all" when none records one). */
export function getSourceRoutingMode(routingEdges: Edge[]): EdgeRoutingMode {
  const recorded = routingEdges
    .map((edge) => (edge.data as EdgeConditionData | undefined)?.routingMode)
    .find((mode) => mode === "first" || mode === "all");
  return recorded ?? "all";
}

/**
 * Problems that make the conditional connections of a pipeline invalid (the pipeline engine rejects them
 * when it builds the pipeline). Only the connections that take part in a source's conditional routing are
 * checked; its ordinary connections are not. `nodeName` turns an executor id into a readable name.
 */
export function findConditionalEdgeIssues(edges: Edge[], nodeName: (nodeId: string) => string = (id) => id): string[] {
  const routingBySource = new Map<string, Edge[]>();
  edges.filter(isInConditionalRouting).forEach((edge) => {
    routingBySource.set(edge.source, [...(routingBySource.get(edge.source) ?? []), edge]);
  });

  const issues: string[] = [];
  routingBySource.forEach((routing, source) => {
    if (!routing.some(hasEdgeCondition)) return;

    const defaults = routing.filter((edge) => (edge.data as EdgeConditionData | undefined)?.isDefault);
    if (defaults.length > 1) {
      issues.push(`"${nodeName(source)}" has more than one default connection.`);
    }
    if (getSourceRoutingMode(routing) === "first") {
      routing
        .filter((edge) => !hasEdgeCondition(edge))
        .forEach((edge) => {
          issues.push(
            `First match: the connection "${nodeName(source)}" → "${nodeName(edge.target)}" needs a condition or must be the default route.`
          );
        });
    }
  });
  return issues;
}

function toConditionalYamlEdge(source: string, routing: Edge[]): YamlEdge {
  return {
    from: source,
    to: routing.map((edge) => {
      const data = edge.data as EdgeConditionData | undefined;
      const target: ConditionalEdgeTarget = { target: edge.target };
      if (data?.isDefault) {
        target.condition = DEFAULT_ROUTE_CONDITION;
      } else if (data?.condition?.trim()) {
        target.condition = data.condition.trim();
      }
      return target;
    }),
    type: getSourceRoutingMode(routing) === "first" ? "conditional" : "conditional_parallel",
  };
}

/**
 * Convert ReactFlow nodes and edges to YAML format
 */
export function nodesToYaml(
  nodes: Node[],
  edges: Edge[],
  pipelineName?: string,
  pipelineDescription?: string
): string {
  // The connections of a source that take part in its conditional routing (a condition, the default route or
  // the routing mode on the edge) are written as one conditional edge. The other connections of that source
  // stay ordinary and go through the sequential, parallel and join logic below. A routing without any
  // condition or default is not conditional.
  const routingBySource = new Map<string, Edge[]>();
  edges.filter(isInConditionalRouting).forEach((edge) => {
    routingBySource.set(edge.source, [...(routingBySource.get(edge.source) ?? []), edge]);
  });
  const conditionalRoutings = new Map<string, Edge[]>();
  routingBySource.forEach((routing, source) => {
    if (routing.some(hasEdgeCondition)) conditionalRoutings.set(source, routing);
  });
  const isConditionalEdge = (edge: Edge) => conditionalRoutings.get(edge.source)?.includes(edge) ?? false;

  // Group the ordinary edges by source to detect parallel patterns
  const edgesBySource = new Map<string, string[]>();
  const edgesByTarget = new Map<string, string[]>();
  
  edges.forEach((edge) => {
    if (isConditionalEdge(edge)) return;

    // Group by source
    if (!edgesBySource.has(edge.source)) {
      edgesBySource.set(edge.source, []);
    }
    edgesBySource.get(edge.source)!.push(edge.target);
    
    // Group by target
    if (!edgesByTarget.has(edge.target)) {
      edgesByTarget.set(edge.target, []);
    }
    edgesByTarget.get(edge.target)!.push(edge.source);
  });
  
  // Convert edges to YAML format
  const yamlEdges: YamlEdge[] = [];
  
  const processedPairs = new Set<string>();
  
  edges.forEach((edge) => {
    // Conditional routing: one edge per source with a target object per connection
    if (isConditionalEdge(edge)) {
      const pairKey = `conditional:${edge.source}`;
      if (!processedPairs.has(pairKey)) {
        yamlEdges.push(toConditionalYamlEdge(edge.source, conditionalRoutings.get(edge.source)!));
        processedPairs.add(pairKey);
      }
      return;
    }

    const sourceTargets = edgesBySource.get(edge.source) || [];
    const targetSources = edgesByTarget.get(edge.target) || [];
    
    // Check if this is a parallel fan-out (one source, multiple targets)
    if (sourceTargets.length > 1) {
      const pairKey = `${edge.source}->${sourceTargets.sort().join(",")}`;
      if (!processedPairs.has(pairKey)) {
        yamlEdges.push({
          from: edge.source,
          to: sourceTargets,
          type: "parallel",
        });
        processedPairs.add(pairKey);
      }
    }
    // Check if this is a join fan-in (multiple sources, one target)
    else if (targetSources.length > 1) {
      const pairKey = `${targetSources.sort().join(",")}->${edge.target}`;
      if (!processedPairs.has(pairKey)) {
        yamlEdges.push({
          from: targetSources,
          to: edge.target,
          type: "join",
          wait_strategy: "all",
        });
        processedPairs.add(pairKey);
      }
    }
    // Simple sequential edge
    else {
      const pairKey = `${edge.source}->${edge.target}`;
      if (!processedPairs.has(pairKey)) {
        yamlEdges.push({
          from: edge.source,
          to: edge.target,
          type: "sequential",
        });
        processedPairs.add(pairKey);
      }
    }
  });

  const pipelineData: PipelineYamlFormat = {
    pipeline: {
      name: pipelineName || "Untitled Pipeline",
      description: pipelineDescription || "",
      executors: nodes.map((node) => {
        // Extract the actual settings from node.data.config
        const actualSettings = node.data.config?.settings || {};
        
        const executor: any = {
          id: node.id,
          name: node.data.config?.name || node.data.label || node.data.executor?.name || "Unnamed",
          type: node.data.executor?.id || "unknown",
          position: {
            x: Math.round(node.position.x),
            y: Math.round(node.position.y),
          },
          ...(node.data.config?.description || node.data.executor?.description
            ? { description: node.data.config?.description || node.data.executor.description }
            : {}),
          ...(Object.keys(actualSettings).length > 0
            ? { settings: actualSettings }
            : {}),
        };

        // Handle sub-pipeline with pipeline reference
        if (node.type === "subpipeline" && (node.data.selectedPipelineId || node.data.config?.selectedPipelineId)) {
          executor.settings = {
            ...(executor.settings || {}),
            pipeline_id: node.data.selectedPipelineId || node.data.config?.selectedPipelineId,
            pipeline: node.data.selectedPipelineName || node.data.config?.selectedPipelineName || "Unknown Pipeline",
          };
        }

        return executor;
      }),
      edges: yamlEdges,
    },
  };

  return yaml.dump(pipelineData, {
    indent: 2,
    lineWidth: 120,
    noRefs: true,
    //flowLevel: 3, // Use flow style for nested arrays (like edge to/from arrays)
  });
}

/**
 * Convert YAML string back to ReactFlow nodes and edges
 */
export function yamlToNodes(
  yamlString: string,
  executorTypes: ExecutorWithUI[]
): {
  nodes: Node[];
  edges: Edge[];
  pipelineName: string;
  pipelineDescription: string;
} {
  try {
    const data = yaml.load(yamlString) as PipelineYamlFormat;

    if (!data.pipeline) {
      throw new Error("Invalid pipeline YAML: missing 'pipeline' key");
    }

    const { pipeline } = data;

    // Convert executors to nodes
    const nodes: Node[] = (pipeline.executors || []).map((executor, executorIndex) => {
      // Find the executor type from the catalog
      const executorType = executorTypes.find((et) => et.id === executor.type);

      // Separate pipeline_id from regular settings for sub-pipelines
      const { pipeline_id, pipeline, ...regularSettings } = executor.settings || {};
      
      const nodeData: any = {
        label: executor.name,
        executor: executorType || {
          id: executor.type,
          name: executor.name,
          category: "unknown",
          color: "bg-gray-500",
          icon: null,
          description: executor.description || "",
        },
        config: {
          name: executor.name,
          description: executor.description || "",
          settings: regularSettings,
        },
      };

      // Handle sub-pipeline with pipeline reference
      if (executorType?.category === "pipeline" && pipeline_id) {
        nodeData.selectedPipelineId = pipeline_id;
        nodeData.config.selectedPipelineId = pipeline_id;
        nodeData.selectedPipelineName = pipeline;
        nodeData.config.selectedPipelineName = pipeline;
      }

      // Determine node type based on category
      const getNodeType = (et: typeof executorType): string => {
        if (et?.category === "pipeline") return "subpipeline";
        if (et?.category === "control_flow" || et?.id === "for_each_content") return "foreachcontent";
        return "executor";
      };

      return {
        id: executor.id,
        type: getNodeType(executorType),
        // Executors without a saved position get a deterministic single-column layout
        position: executor.position || { x: 250, y: executorIndex * 150 },
        data: nodeData,
      };
    });

    // Convert connections to edges
    const edges: Edge[] = [];
    const edgeMap = new Map<string, boolean>(); // Track processed edges
    
    (pipeline.edges || []).forEach((edgeDef, index) => {
      const from = edgeDef.from;
      const to = edgeDef.to;
      const targets = Array.isArray(to) ? to : isTargetObject(to) ? [to] : [];

      // Conditional edge: `to` holds target objects ({ target, condition? }), one canvas edge per target
      if (targets.some(isTargetObject)) {
        if (typeof from !== "string") {
          throw new Error("A conditional edge needs a single source in 'from'");
        }
        // `conditional` (also the default for target objects) = first match, `conditional_parallel` = every match
        const routingMode: EdgeRoutingMode =
          edgeDef.type === "conditional_parallel" || edgeDef.type === "parallel" ? "all" : "first";

        targets.forEach((entry) => {
          const targetId = isTargetObject(entry) ? entry.target : entry;
          if (typeof targetId !== "string" || targetId === "") {
            throw new Error(`An edge from '${from}' has a target without a 'target' id`);
          }
          const rawCondition = isTargetObject(entry) && entry.condition != null ? String(entry.condition).trim() : "";
          const data: EdgeConditionData = { routingMode };
          if (rawCondition.toLowerCase() === DEFAULT_ROUTE_CONDITION) {
            data.isDefault = true;
          } else if (rawCondition) {
            data.condition = rawCondition;
          }

          const edgeKey = `${from}->${targetId}`;
          if (!edgeMap.has(edgeKey)) {
            edges.push(
              setEdgeConditionData(
                {
                  id: `${from}-${targetId}-${edges.length}`,
                  source: from,
                  target: targetId,
                  type: "default",
                  markerEnd: { type: MarkerType.ArrowClosed },
                },
                data
              )
            );
            edgeMap.set(edgeKey, true);
          }
        });
      }
      // Handle parallel edges: from -> [to1, to2, to3]
      else if (typeof from === "string" && Array.isArray(to)) {
        (to as string[]).forEach((target) => {
          const edgeKey = `${from}->${target}`;
          if (!edgeMap.has(edgeKey)) {
            edges.push({
              id: `${from}-${target}-${edges.length}`,
              source: from,
              target: target,
              type: "default",
              animated: true,
              markerEnd: { type: "arrowclosed" as any },
              style: { stroke: "hsl(var(--secondary))", strokeWidth: 2 },
            });
            edgeMap.set(edgeKey, true);
          }
        });
      }
      // Handle join edges: [from1, from2] -> to
      else if (Array.isArray(from) && typeof to === "string") {
        from.forEach((source) => {
          const edgeKey = `${source}->${to}`;
          if (!edgeMap.has(edgeKey)) {
            edges.push({
              id: `${source}-${to}-${edges.length}`,
              source: source,
              target: to,
              type: "default",
              animated: true,
              markerEnd: { type: "arrowclosed" as any },
              style: { stroke: "hsl(var(--secondary))", strokeWidth: 2 },
            });
            edgeMap.set(edgeKey, true);
          }
        });
      }
      // Handle sequential edge: from -> to
      else if (typeof from === "string" && typeof to === "string") {
        const edgeKey = `${from}->${to}`;
        if (!edgeMap.has(edgeKey)) {
          edges.push({
            id: `${from}-${to}-${edges.length}`,
            source: from,
            target: to,
            type: "default",
            animated: true,
            markerEnd: { type: "arrowclosed" as any },
            style: { stroke: "hsl(var(--secondary))", strokeWidth: 2 },
          });
          edgeMap.set(edgeKey, true);
        }
      }
    });

    // No explicit edges: connect consecutive executors of execution_sequence
    if (
      (!pipeline.edges || pipeline.edges.length === 0) &&
      Array.isArray(pipeline.execution_sequence)
    ) {
      const sequence = pipeline.execution_sequence;
      for (let index = 0; index < sequence.length - 1; index++) {
        const from = sequence[index];
        const to = sequence[index + 1];
        if (typeof from !== "string" || typeof to !== "string") continue;

        const edgeKey = `${from}->${to}`;
        if (!edgeMap.has(edgeKey)) {
          edges.push({
            id: `${from}-${to}-${index}`,
            source: from,
            target: to,
            type: "default",
            animated: true,
            markerEnd: { type: MarkerType.ArrowClosed },
            style: { stroke: "hsl(var(--secondary))", strokeWidth: 2 },
          });
          edgeMap.set(edgeKey, true);
        }
      }
    }

    return {
      nodes,
      edges,
      pipelineName: pipeline.name || "Untitled Pipeline",
      pipelineDescription: pipeline.description || "",
    };
  } catch (error) {
    throw new Error(
      `Failed to parse YAML: ${error instanceof Error ? error.message : "Unknown error"}`
    );
  }
}

/**
 * Validate YAML syntax without converting
 */
export function validateYaml(yamlString: string): {
  isValid: boolean;
  error?: string;
} {
  try {
    yaml.load(yamlString);
    return { isValid: true };
  } catch (error) {
    return {
      isValid: false,
      error: error instanceof Error ? error.message : "Invalid YAML syntax",
    };
  }
}
