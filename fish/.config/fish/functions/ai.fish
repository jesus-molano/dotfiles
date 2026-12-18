function ai --description "Run the active AI provider CLI in the current directory"
    set -l bin claude
    if command -q ai-provider
        set -l resolved (ai-provider cli 2>/dev/null)
        if test -z "$resolved"
            echo "No se pudo resolver el CLI del proveedor IA activo" >&2
            return 2
        end
        set bin "$resolved"
    end

    if not command -q "$bin"
        echo "No se encuentra el binario $bin" >&2
        return 127
    end

    command "$bin" $argv
end
