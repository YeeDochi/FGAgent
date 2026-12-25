-keepattributes LineNumberTable,SourceFile
-keep class org.opencv.core.CvException { *; }

# Its native code looks classes and members up by name
-keep class ai.onnxruntime.** { *; }

# Enum constants go into SharedPreferences by name and come back through enumValueOf,
# so their names have to survive obfuscation.
-keep class io.github.fate_grand_automata.scripts.enums.* { *; }
