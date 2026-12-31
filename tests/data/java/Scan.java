import java.util.*;
import java.io.*;
public class Scan { public static void main(String[] args) throws IOException { Scanner sc = new Scanner("3 4\nhello world\n5"); int a = sc.nextInt(), b = sc.nextInt(); sc.nextLine(); String l = sc.nextLine(); System.out.println(a + b + l + sc.hasNextInt() + sc.nextInt()); BufferedReader br = new BufferedReader(new StringReader("x\ny")); String s; while ((s = br.readLine()) != null) System.out.println("> " + s); BufferedReader in = new BufferedReader(new InputStreamReader(System.in)); System.out.println(in.readLine()); } }
