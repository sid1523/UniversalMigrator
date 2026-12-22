/** Runs one conformance program by name. */
public class Runner {
    public static void main(String[] args) throws Exception {
        String[] rest = new String[0];
        switch (args[0]) {
            case "Basics" -> Basics.main(rest);
            case "Collections_" -> Collections_.main(rest);
            case "Control" -> Control.main(rest);
            case "Corners" -> Corners.main(rest);
            case "Dates" -> Dates.main(rest);
            case "Files_" -> Files_.main(rest);
            case "Formats" -> Formats.main(rest);
            case "Io" -> Io.main(rest);
            case "Lambdas" -> Lambdas.main(rest);
            case "Names" -> Names.main(rest);
            case "Numbers" -> Numbers.main(rest);
            case "Objects_" -> Objects_.main(rest);
            case "Strings" -> Strings.main(rest);
            case "Threads" -> Threads.main(rest);
            case "Time" -> Time.main(rest);
            default -> throw new IllegalArgumentException(args[0]);
        }
    }
}
