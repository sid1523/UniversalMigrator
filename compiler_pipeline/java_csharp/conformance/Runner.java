/** Runs one conformance program by name. */
public class Runner {
    public static void main(String[] args) throws Exception {
        String[] rest = new String[0];
        switch (args[0]) {
            case "BufferViews" -> BufferViews.main(rest);
            case "CharsetTables" -> CharsetTables.main(rest);
            case "PrintStreams" -> PrintStreams.main(rest);
            case "Overloads" -> Overloads.main(rest);
            case "Proxies" -> Proxies.main(rest);
            case "ByteText" -> ByteText.main(rest);
            case "WriterHalves" -> WriterHalves.main(rest);
            case "AnnotationPlaces" -> AnnotationPlaces.main(rest);
            case "FieldKinds" -> FieldKinds.main(rest);
            case "Constructors" -> Constructors.main(rest);
            case "Annotations" -> Annotations.main(rest);
            case "AnnotationsReflect" -> AnnotationsReflect.main(rest);
            case "Basics" -> Basics.main(rest);
            case "Collections_" -> Collections_.main(rest);
            case "Control" -> Control.main(rest);
            case "Corners" -> Corners.main(rest);
            case "Dates" -> Dates.main(rest);
            case "DynamicProxies" -> DynamicProxies.main(rest);
            case "ObjectStreams" -> ObjectStreams.main(rest);
            case "Serialization" -> Serialization.main(rest);
            case "StreamBytes" -> StreamBytes.main(rest);
            case "StreamLibrary" -> StreamLibrary.main(rest);
            case "Fdlibm" -> Fdlibm.main(rest);
            case "Files_" -> Files_.main(rest);
            case "Formats" -> Formats.main(rest);
            case "Groups" -> Groups.main(rest);
            case "Io" -> Io.main(rest);
            case "Lambdas" -> Lambdas.main(rest);
            case "Generics" -> Generics.main(rest);
            case "Handles" -> Handles.main(rest);
            case "Locales" -> Locales.main(rest);
            case "Names" -> Names.main(rest);
            case "Methods" -> Methods.main(rest);
            case "Numbers" -> Numbers.main(rest);
            case "Objects_" -> Objects_.main(rest);
            case "Reflect" -> Reflect.main(rest);
            case "Strings" -> Strings.main(rest);
            case "Threads" -> Threads.main(rest);
            case "Time" -> Time.main(rest);
            default -> throw new IllegalArgumentException(args[0]);
        }
    }
}
