// Static metadata inventory only; does not execute the analyzed image.
//@category Analysis
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.util.*;
import java.nio.file.*;
import com.google.gson.GsonBuilder;

public class NativeBoundaryInventory extends GhidraScript {
    protected void run() throws Exception {
        Map<String,Object> output = new LinkedHashMap<>();
        output.put("program_name", currentProgram.getName());
        output.put("program_sha256", currentProgram.getExecutableSHA256());
        output.put("language", currentProgram.getLanguageID().toString());
        output.put("image_base", currentProgram.getImageBase().toString());
        output.put("target_executed", false);
        output.put("pseudocode_or_instructions_included", false);
        List<Map<String,Object>> strings = new ArrayList<>();
        DataIterator iterator = currentProgram.getListing().getDefinedData(true);
        while(iterator.hasNext() && !monitor.isCancelled()) {
            Data data = iterator.next();
            Object value = data.getValue();
            if(!(value instanceof String)) continue;
            String text = (String)value;
            if(!text.matches("[A-Za-z_][A-Za-z0-9_]{2,80}")) continue;
            if(!text.toLowerCase().matches(".*(quad|mesh|smooth|tri|face|seed|fill|relax|grid|merge|boundary|loop|poisson|lattice|pybind).*")) continue;
            Map<String,Object> row = new LinkedHashMap<>();
            row.put("name", text);
            row.put("address", data.getAddress().toString());
            List<Map<String,Object>> refs = new ArrayList<>();
            for(Reference reference : getReferencesTo(data.getAddress())) {
                Map<String,Object> ref = new LinkedHashMap<>();
                ref.put("from", reference.getFromAddress().toString());
                ref.put("type", reference.getReferenceType().toString());
                Function owner = currentProgram.getFunctionManager().getFunctionContaining(reference.getFromAddress());
                ref.put("function", owner == null ? null : owner.getName());
                ref.put("entry", owner == null ? null : owner.getEntryPoint().toString());
                refs.add(ref);
            }
            row.put("references", refs);
            strings.add(row);
        }
        output.put("identifier_strings", strings);
        FunctionManager fm = currentProgram.getFunctionManager();
        output.put("function_count", fm.getFunctionCount());
        List<Map<String,Object>> functions = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        ArrayDeque<Function> queue = new ArrayDeque<>();
        Map<String,Integer> depths = new HashMap<>();
        for(Function function : fm.getFunctions(true)) {
            if(function.getName().equals("PyInit__ownmesh")) {
                queue.add(function);
                depths.put(function.getEntryPoint().toString(), 0);
            }
        }
        while(!queue.isEmpty() && functions.size() < 100 && !monitor.isCancelled()) {
            Function function = queue.remove();
            String entry = function.getEntryPoint().toString();
            if(!seen.add(entry)) continue;
            int depth = depths.getOrDefault(entry, 2);
            Map<String,Object> row = new LinkedHashMap<>();
            row.put("name", function.getName());
            row.put("entry", entry);
            row.put("depth", depth);
            row.put("external", function.isExternal());
            List<Map<String,Object>> calls = new ArrayList<>();
            for(Function callee : function.getCalledFunctions(monitor)) {
                Map<String,Object> call = new LinkedHashMap<>();
                String target = callee.getEntryPoint().toString();
                call.put("name", callee.getName());
                call.put("entry", target);
                call.put("external", callee.isExternal());
                calls.add(call);
                if(depth < 2 && !callee.isExternal() && !seen.contains(target)) {
                    depths.putIfAbsent(target, depth+1);
                    queue.add(callee);
                }
            }
            row.put("called_functions", calls);
            functions.add(row);
        }
        output.put("initializer_call_graph_depth_2", functions);
        output.put("limitations", List.of(
            "Identifiers and static references are candidate method boundaries, not proven Python-callable APIs.",
            "Indirect runtime registration and calls may remain unresolved.",
            "No target function was executed and no mesh algorithm was reconstructed.",
            "Standard Ghidra analysis generated names and call edges; they are analysis observations."));
        Files.writeString(Path.of(getScriptArgs()[0]), new GsonBuilder().setPrettyPrinting().create().toJson(output));
        println("NATIVE_BOUNDARY_COMPLETE identifiers=" + strings.size() + " functions=" + fm.getFunctionCount());
    }
}
